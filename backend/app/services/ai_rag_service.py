from __future__ import annotations

import datetime
import json
import re
import uuid
from typing import Any, Dict, List, Optional

from app.core.security import AuthenticatedUser, write_activity_log
from app.db.connection import is_postgres_connection
from app.services.ai_citation_service import build_rag_citations, format_rag_citations_markdown
from app.services.hr_policy_rag_service import (
    has_ready_hr_policy_store,
    retrieve_hr_policy_chunks,
)
from app.services.rag_chunker import DEFAULT_CHUNK_OVERLAP, chunk_document_text
from app.services.rag_document_processor import (
    ExtractedDocument,
    RagDocumentProcessingError,
    extract_file_type_label,
    prepare_raw_text_document,
    validate_and_extract_file,
)
from app.services.rag_embeddings import (
    EmbeddingProvider,
    EmbeddingProviderError,
    get_hr_policy_gemini_embedding_provider,
    read_embedding_settings,
    resolve_embedding_provider,
    tokenize_vietnamese_for_rag,
    vector_to_json,
    vector_to_pg_literal,
)
from app.services.rag_retriever import HybridRetriever, _detect_pgvector_schema, _parse_json_meta
from app.services.rag_seed_content import BASELINE_RAG_POLICY_CONTENT
from app.services.rag_security import VALID_DOC_VISIBILITIES, get_allowed_visibilities, wrap_untrusted_rag_context

_RETRIEVER = HybridRetriever()


def _validate_iso_date(val: Optional[str], field_name: str) -> Optional[str]:
    if val is None or not str(val).strip():
        return None
    s = str(val).strip()[:10]
    try:
        datetime.date.fromisoformat(s)
        return s
    except ValueError as exc:
        raise RagDocumentProcessingError(f"Định dạng ngày {field_name} không hợp lệ (yêu cầu YYYY-MM-DD).") from exc


def _validate_visibility(visibility: Optional[str]) -> str:
    vis = (visibility or "all").strip().lower()
    if vis not in VALID_DOC_VISIBILITIES:
        raise RagDocumentProcessingError(
            f"Phạm vi truy cập tài liệu '{vis}' không hợp lệ. Chỉ chấp nhận: {', '.join(VALID_DOC_VISIBILITIES)}."
        )
    return vis


def _insert_indexed_chunks(
    conn: Any,
    doc_id: int,
    text: str,
    doc_meta: Dict[str, Any],
    allow_offline_fallback: bool = True,
    override_embedding_provider: Optional[str] = None,
) -> Dict[str, Any]:
    """Chunk, scan prompt injection, compute real embeddings, and persist document_chunks atomically."""
    emb_cfg = read_embedding_settings(conn)
    chunk_size = int(emb_cfg.get("chunk_size", 600))
    chunks = chunk_document_text(text, chunk_size=chunk_size, chunk_overlap=DEFAULT_CHUNK_OVERLAP, doc_meta=doc_meta)
    if not chunks:
        raise RagDocumentProcessingError("Không thể tách được đoạn nội dung hợp lệ từ tài liệu.")

    emb_res = resolve_embedding_provider(
        conn,
        allow_offline_fallback=allow_offline_fallback,
        override_provider=override_embedding_provider,
    )
    provider = emb_res.provider
    offline_fallback = emb_res.offline_fallback
    fallback_reason = emb_res.fallback_reason

    from app.services.rag_security import scan_text_for_prompt_injection

    # Embed sanitized text for injection-flagged chunks so attacker directives can NEVER poison vector search!
    texts_to_embed: List[str] = []
    for c in chunks:
        if c.metadata.get("injection_flagged"):
            san = scan_text_for_prompt_injection(c.content)["sanitized_text"]
            texts_to_embed.append(san if san else c.content)
        else:
            texts_to_embed.append(c.content)

    try:
        vectors = provider.embed_texts(texts_to_embed)
    except EmbeddingProviderError as exc:
        if not allow_offline_fallback:
            raise
        from app.services.rag_embeddings import LocalFeatureHashEmbeddingProvider

        provider = LocalFeatureHashEmbeddingProvider()
        offline_fallback = True
        fallback_reason = str(exc)
        vectors = provider.embed_texts(texts_to_embed)

    if len(vectors) != len(chunks) or any(not v for v in vectors):
        raise EmbeddingProviderError("Số lượng hoặc dữ liệu vector embedding trả về không đầy đủ.")

    pg = is_postgres_connection(conn)
    vec_schema = _detect_pgvector_schema(conn) if pg else ""
    conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (doc_id,))

    flagged_count = 0
    quarantined_count = 0
    dim = len(vectors[0])

    for chunk, vec in zip(chunks, vectors):
        if chunk.metadata.get("injection_flagged"):
            flagged_count += 1
        if chunk.metadata.get("quarantined"):
            quarantined_count += 1
        c_meta_json = json.dumps(chunk.metadata, ensure_ascii=False)
        if pg:
            vec_lit = vector_to_pg_literal(vec)
            conn.execute(
                f"""
                INSERT INTO public.document_chunks (
                    document_id, chunk_index, content, embedding, embedding_model, embedding_dim, metadata
                ) VALUES (?, ?, ?, (?)::{vec_schema}.vector, ?, ?, ?::jsonb)
                """,
                (doc_id, chunk.chunk_index, chunk.content, vec_lit, provider.model_name, dim, c_meta_json),
            )
        else:
            vec_json = vector_to_json(vec)
            conn.execute(
                """
                INSERT INTO document_chunks (
                    document_id, chunk_index, content, embedding_model, embedding_json, embedding_dim, metadata
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (doc_id, chunk.chunk_index, chunk.content, provider.model_name, vec_json, dim, c_meta_json),
            )

    return {
        "chunk_count": len(chunks),
        "embedding_model": provider.model_name,
        "embedding_dim": dim,
        "chunk_size_used": chunk_size,
        "offline_fallback": offline_fallback,
        "fallback_reason": fallback_reason,
        "injection_flagged_chunks": flagged_count,
        "quarantined_chunks": quarantined_count,
    }


def ingest_rag_document(
    conn: Any,
    actor_user_id: Optional[str],
    title: str,
    original_file_name: str,
    document_type: str = "policy",
    version_label: Optional[str] = "v1.0",
    content: Optional[str] = None,
    raw_bytes: Optional[bytes] = None,
    visibility: str = "all",
    effective_from: Optional[str] = None,
    effective_to: Optional[str] = None,
    supersedes_document_id: Optional[int] = None,
    allow_offline_fallback: bool = True,
    override_embedding_provider: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate, extract, version, chunk, embed, and index a RAG document honestly (sets status='failed' on error)."""
    clean_title = (title or "").strip()
    if len(clean_title) < 2:
        raise RagDocumentProcessingError("Tiêu đề tài liệu phải có tối thiểu 2 ký tự.")

    vis = _validate_visibility(visibility)
    eff_from = _validate_iso_date(effective_from, "effective_from")
    eff_to = _validate_iso_date(effective_to, "effective_to")
    if eff_from and eff_to and eff_to < eff_from:
        raise RagDocumentProcessingError("Ngày hết hiệu lực (effective_to) phải lớn hơn hoặc bằng ngày bắt đầu (effective_from).")

    if raw_bytes is not None:
        extracted: ExtractedDocument = validate_and_extract_file(original_file_name, raw_bytes)
    else:
        extracted = prepare_raw_text_document(original_file_name, content or "")

    # Verify supersedes_document_id exists if provided
    if supersedes_document_id is not None:
        prev_doc = conn.execute(
            "SELECT document_id, title, version_label FROM company_documents WHERE document_id = ?",
            (supersedes_document_id,),
        ).fetchone()
        if not prev_doc:
            raise RagDocumentProcessingError(f"Không tìm thấy tài liệu phiên bản trước (#{supersedes_document_id}).")

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    storage_path = f"policies/{uuid.uuid4().hex[:8]}_{extracted.original_file_name}"
    init_meta = json.dumps(
        {**extracted.metadata, "indexing_state": "processing"},
        ensure_ascii=False,
    )
    pg = is_postgres_connection(conn)

    # Step 1: Insert document initially with status='processing' (NEVER mark 'active' before indexing completes!)
    if pg:
        cur = conn.execute(
            """
            INSERT INTO public.company_documents (
                title, original_file_name, storage_bucket, storage_path, document_type,
                version_label, status, checksum_sha256, uploaded_by_user_id, metadata,
                source_content, visibility, effective_from, effective_to, is_current, supersedes_document_id
            ) VALUES (?, ?, 'hr-documents', ?, ?, ?, 'processing', ?, ?, ?::jsonb, ?, ?, CAST(? AS DATE), CAST(? AS DATE), 1, ?)
            """,
            (
                clean_title,
                extracted.original_file_name,
                storage_path,
                document_type.strip(),
                version_label or "v1.0",
                extracted.checksum_sha256,
                actor_user_id,
                init_meta,
                extracted.text,
                vis,
                eff_from,
                eff_to,
                supersedes_document_id,
            ),
        )
    else:
        cur = conn.execute(
            """
            INSERT INTO company_documents (
                title, original_file_name, storage_bucket, storage_path, document_type,
                version_label, status, checksum_sha256, uploaded_by_user_id, metadata,
                source_content, visibility, effective_from, effective_to, is_current, supersedes_document_id
            ) VALUES (?, ?, 'hr-documents', ?, ?, ?, 'processing', ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                clean_title,
                extracted.original_file_name,
                storage_path,
                document_type.strip(),
                version_label or "v1.0",
                extracted.checksum_sha256,
                actor_user_id,
                init_meta,
                extracted.text,
                vis,
                eff_from,
                eff_to,
                supersedes_document_id,
            ),
        )
    doc_id = int(cur.lastrowid)

    # Step 2: Run real chunking + injection scan + real embedding + persistence
    try:
        idx_stats = _insert_indexed_chunks(
            conn,
            doc_id=doc_id,
            text=extracted.text,
            doc_meta={
                "title": clean_title,
                "version_label": version_label or "v1.0",
                "document_type": document_type.strip(),
                "visibility": vis,
                "effective_from": eff_from,
                "effective_to": eff_to,
            },
            allow_offline_fallback=allow_offline_fallback,
            override_embedding_provider=override_embedding_provider,
        )
    except Exception as exc:
        # Honest failure handling: persist status='failed' with explicit error message instead of faking success
        fail_meta = json.dumps(
            {**extracted.metadata, "indexing_state": "failed", "error": str(exc)[:400]},
            ensure_ascii=False,
        )
        if pg:
            conn.execute(
                "UPDATE public.company_documents SET status = 'failed', is_current = 0, metadata = ?::jsonb WHERE document_id = ?",
                (fail_meta, doc_id),
            )
        else:
            conn.execute(
                "UPDATE company_documents SET status = 'failed', is_current = 0, metadata = ? WHERE document_id = ?",
                (fail_meta, doc_id),
            )
        conn.commit()
        raise

    # Step 3: Archive superseded version cleanly (NEVER delete historical policy records!)
    if supersedes_document_id is not None:
        conn.execute(
            "UPDATE company_documents SET status = 'archived', is_current = 0 WHERE document_id = ?",
            (supersedes_document_id,),
        )

    final_meta = json.dumps(
        {
            **extracted.metadata,
            "indexing_state": "indexed",
            "chunks_indexed": idx_stats["chunk_count"],
            "embedding_model": idx_stats["embedding_model"],
            "embedding_dim": idx_stats["embedding_dim"],
            "chunk_size_used": idx_stats["chunk_size_used"],
            "offline_fallback": idx_stats["offline_fallback"],
            "injection_flagged_chunks": idx_stats["injection_flagged_chunks"],
            "quarantined_chunks": idx_stats["quarantined_chunks"],
        },
        ensure_ascii=False,
    )
    if pg:
        conn.execute(
            "UPDATE public.company_documents SET status = 'active', processed_at = ?, metadata = ?::jsonb WHERE document_id = ?",
            (now_str, final_meta, doc_id),
        )
    else:
        conn.execute(
            "UPDATE company_documents SET status = 'active', processed_at = ?, metadata = ? WHERE document_id = ?",
            (now_str, final_meta, doc_id),
        )

    if actor_user_id:
        write_activity_log(
            conn,
            actor_user_id=actor_user_id,
            action="upload_rag_document",
            entity_type="company_document",
            entity_id=str(doc_id),
            after_obj={
                "title": clean_title,
                "file": extracted.original_file_name,
                "version_label": version_label or "v1.0",
                "visibility": vis,
                "chunks": idx_stats["chunk_count"],
                "embedding_model": idx_stats["embedding_model"],
                "supersedes_document_id": supersedes_document_id,
            },
        )
    conn.commit()

    return {
        "status": "ok",
        "document_id": doc_id,
        "title": clean_title,
        "original_file_name": extracted.original_file_name,
        "version_label": version_label or "v1.0",
        "visibility": vis,
        "effective_from": eff_from,
        "effective_to": eff_to,
        "supersedes_document_id": supersedes_document_id,
        "checksum_sha256": extracted.checksum_sha256,
        **idx_stats,
    }


def reindex_rag_document_real(
    conn: Any,
    doc_id: int,
    actor_user_id: Optional[str] = None,
    allow_offline_fallback: bool = True,
    override_embedding_provider: Optional[str] = None,
) -> Dict[str, Any]:
    """Perform a REAL re-index: re-chunk from source_content, re-scan injection, recompute embeddings, update DB."""
    doc = conn.execute("SELECT * FROM company_documents WHERE document_id = ?", (doc_id,)).fetchone()
    if not doc:
        raise KeyError(f"Không tìm thấy tài liệu RAG #{doc_id}.")

    doc_dict = dict(doc)
    source_text = (doc_dict.get("source_content") or "").strip()
    if not source_text:
        # Backward-compat reconstruction for legacy rows uploaded before Phase 2 source_content column
        old_chunks = conn.execute(
            "SELECT content FROM document_chunks WHERE document_id = ? ORDER BY chunk_index ASC",
            (doc_id,),
        ).fetchall()
        source_text = "\n\n".join(str(r["content"]) for r in old_chunks if r["content"]).strip()

    if len(source_text) < 10:
        raise RagDocumentProcessingError(
            f"Tài liệu #{doc_id} không có nội dung nguồn để thực hiện re-index."
        )

    pg = is_postgres_connection(conn)
    prev_status = doc_dict.get("status") or "active"
    existing_meta = _parse_json_meta(doc_dict.get("metadata"))
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn.execute("UPDATE company_documents SET status = 'processing' WHERE document_id = ?", (doc_id,))

    try:
        idx_stats = _insert_indexed_chunks(
            conn,
            doc_id=doc_id,
            text=source_text,
            doc_meta={
                "title": doc_dict["title"],
                "version_label": doc_dict.get("version_label") or "v1.0",
                "document_type": doc_dict.get("document_type") or "policy",
                "visibility": doc_dict.get("visibility") or "all",
                "effective_from": doc_dict.get("effective_from"),
                "effective_to": doc_dict.get("effective_to"),
            },
            allow_offline_fallback=allow_offline_fallback,
            override_embedding_provider=override_embedding_provider,
        )
    except Exception as exc:
        fail_meta = json.dumps({**existing_meta, "indexing_state": "failed", "error": str(exc)[:400]}, ensure_ascii=False)
        if pg:
            conn.execute(
                "UPDATE public.company_documents SET status = 'failed', metadata = ?::jsonb WHERE document_id = ?",
                (fail_meta, doc_id),
            )
        else:
            conn.execute(
                "UPDATE company_documents SET status = 'failed', metadata = ? WHERE document_id = ?",
                (fail_meta, doc_id),
            )
        conn.commit()
        raise

    new_status = "archived" if prev_status == "archived" else "active"
    new_meta = json.dumps(
        {
            **existing_meta,
            "indexing_state": "indexed",
            "chunks_indexed": idx_stats["chunk_count"],
            "embedding_model": idx_stats["embedding_model"],
            "embedding_dim": idx_stats["embedding_dim"],
            "chunk_size_used": idx_stats["chunk_size_used"],
            "offline_fallback": idx_stats["offline_fallback"],
            "injection_flagged_chunks": idx_stats["injection_flagged_chunks"],
            "quarantined_chunks": idx_stats["quarantined_chunks"],
            "last_reindexed_at": now_str,
        },
        ensure_ascii=False,
    )
    if pg:
        conn.execute(
            """
            UPDATE public.company_documents
            SET status = ?, processed_at = ?, source_content = ?, metadata = ?::jsonb
            WHERE document_id = ?
            """,
            (new_status, now_str, source_text, new_meta, doc_id),
        )
    else:
        conn.execute(
            """
            UPDATE company_documents
            SET status = ?, processed_at = ?, source_content = ?, metadata = ?
            WHERE document_id = ?
            """,
            (new_status, now_str, source_text, new_meta, doc_id),
        )

    if actor_user_id:
        write_activity_log(
            conn,
            actor_user_id=actor_user_id,
            action="reindex_rag_document",
            entity_type="company_document",
            entity_id=str(doc_id),
            after_obj={
                "title": doc_dict["title"],
                "chunk_count": idx_stats["chunk_count"],
                "embedding_model": idx_stats["embedding_model"],
                "processed_at": now_str,
            },
        )
    conn.commit()

    return {
        "status": "ok",
        "document_id": doc_id,
        "document_status": new_status,
        "processed_at": now_str,
        **idx_stats,
    }


def archive_rag_document(
    conn: Any,
    doc_id: int,
    actor_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Archive a document non-destructively so it is excluded from active policy retrieval."""
    res = toggle_rag_document_status(conn=conn, doc_id=doc_id, is_active=False, actor_user_id=actor_user_id)
    return {"status": "ok", "document_id": doc_id, "new_status": res["new_status"]}


def toggle_rag_document_status(
    conn: Any,
    doc_id: int,
    is_active: bool,
    actor_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Activate or deactivate (archive) a RAG document safely without deleting chunks or corrupting other docs."""
    doc = conn.execute(
        """
        SELECT d.document_id, d.title, d.version_label, d.status, COALESCE(d.is_current, 1) AS is_current,
               (SELECT COUNT(*) FROM document_chunks c WHERE c.document_id = d.document_id) AS chunk_count
        FROM company_documents d
        WHERE d.document_id = ?
        """,
        (doc_id,),
    ).fetchone()
    if not doc:
        raise KeyError(f"Không tìm thấy tài liệu RAG #{doc_id}.")

    if is_active:
        if doc["status"] == "failed" or int(doc["chunk_count"] or 0) <= 0:
            raise RagDocumentProcessingError(
                f"Tài liệu #{doc_id} chưa được đánh chỉ mục thành công (0 chunks hoặc trạng thái lỗi). "
                "Vui lòng Re-index hoặc tải lên lại trước khi kích hoạt."
            )
        new_status = "active"
        new_current = 1
        action_name = "activate_rag_document"
    else:
        new_status = "archived"
        new_current = 0
        action_name = "archive_rag_document"

    conn.execute(
        "UPDATE company_documents SET status = ?, is_current = ? WHERE document_id = ?",
        (new_status, new_current, doc_id),
    )
    if actor_user_id:
        write_activity_log(
            conn,
            actor_user_id=actor_user_id,
            action=action_name,
            entity_type="company_document",
            entity_id=str(doc_id),
            before_obj={"status": doc["status"], "is_current": int(doc["is_current"])},
            after_obj={"status": new_status, "is_current": new_current},
        )
    conn.commit()
    return {
        "status": "ok",
        "document_id": doc_id,
        "new_status": new_status,
        "is_active": bool(is_active),
        "is_current": bool(new_current),
    }


def delete_rag_document_safe(
    conn: Any,
    doc_id: int,
    actor_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Atomically delete a RAG document together with all its document_chunks and clear supersedes links."""
    doc = conn.execute(
        """
        SELECT document_id, title, original_file_name, document_type, version_label, status
        FROM company_documents
        WHERE document_id = ?
        """,
        (doc_id,),
    ).fetchone()
    if not doc:
        raise KeyError(f"Không tìm thấy tài liệu RAG #{doc_id}.")

    try:
        conn.execute(
            "UPDATE company_documents SET supersedes_document_id = NULL WHERE supersedes_document_id = ?",
            (doc_id,),
        )
        cur_chunks = conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (doc_id,))
        deleted_chunks = int(cur_chunks.rowcount or 0)
        conn.execute("DELETE FROM company_documents WHERE document_id = ?", (doc_id,))
        if actor_user_id:
            write_activity_log(
                conn,
                actor_user_id=actor_user_id,
                action="delete_rag_document",
                entity_type="company_document",
                entity_id=str(doc_id),
                before_obj={
                    "document_id": int(doc["document_id"]),
                    "title": doc["title"],
                    "original_file_name": doc["original_file_name"],
                    "document_type": doc["document_type"],
                    "version_label": doc["version_label"],
                    "status": doc["status"],
                    "deleted_chunks": deleted_chunks,
                },
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return {
        "status": "ok",
        "deleted_document_id": doc_id,
        "deleted_chunks": deleted_chunks,
    }


def _sanitize_public_doc_metadata(meta: Dict[str, Any]) -> Dict[str, Any]:
    """Strip any internal storage/filesystem path fields from document metadata returned to clients."""
    forbidden_keys = {"storage_path", "storage_bucket", "local_path", "file_path"}
    return {k: v for k, v in meta.items() if k not in forbidden_keys}


def get_rag_document_detail(conn: Any, doc_id: int) -> Dict[str, Any]:
    """Return full sanitized RAG document detail (extracted content, indexing status, error info, and chunks)."""
    row = conn.execute(
        """
        SELECT d.document_id, d.title, d.original_file_name,
               d.document_type, d.version_label, d.status, d.checksum_sha256,
               d.uploaded_by_user_id, u.username AS uploaded_by_username,
               e.full_name AS uploaded_by_name,
               d.uploaded_at, d.processed_at, d.metadata, d.source_content,
               COALESCE(d.visibility, 'all') AS visibility,
               d.effective_from, d.effective_to,
               COALESCE(d.is_current, 1) AS is_current,
               d.supersedes_document_id
        FROM company_documents d
        LEFT JOIN users u ON u.user_id = d.uploaded_by_user_id
        LEFT JOIN employees e ON e.employee_id = u.employee_id
        WHERE d.document_id = ?
        """,
        (doc_id,),
    ).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy tài liệu RAG #{doc_id}.")

    pg = is_postgres_connection(conn)
    has_vec_expr = "(embedding IS NOT NULL)" if pg else "(embedding_json IS NOT NULL)"
    chunk_rows = conn.execute(
        f"""
        SELECT chunk_id, document_id, chunk_index, content, embedding_model, embedding_dim,
               {has_vec_expr} AS has_embedding, metadata, created_at
        FROM document_chunks
        WHERE document_id = ?
        ORDER BY chunk_index ASC
        """,
        (doc_id,),
    ).fetchall()

    chunks: List[Dict[str, Any]] = []
    for cr in chunk_rows:
        citem = dict(cr)
        citem["has_embedding"] = bool(citem.get("has_embedding"))
        citem["metadata"] = _parse_json_meta(citem.get("metadata"))
        chunks.append(citem)

    raw_meta = _parse_json_meta(row["metadata"])
    clean_meta = _sanitize_public_doc_metadata(raw_meta)
    source_text = str(row["source_content"] or "")
    if not source_text and chunks:
        source_text = "\n\n".join(str(c["content"]) for c in chunks if c.get("content"))

    status_val = str(row["status"] or "active")
    is_curr = bool(row["is_current"])
    return {
        "document_id": int(row["document_id"]),
        "title": str(row["title"]),
        "original_file_name": str(row["original_file_name"]),
        "file_type": extract_file_type_label(str(row["original_file_name"] or "")),
        "document_type": str(row["document_type"]),
        "version_label": row["version_label"] or "v1.0",
        "status": status_val,
        "is_current": is_curr,
        "is_active": bool(status_val == "active" and is_curr),
        "visibility": str(row["visibility"] or "all"),
        "effective_from": row["effective_from"],
        "effective_to": row["effective_to"],
        "supersedes_document_id": row["supersedes_document_id"],
        "checksum_sha256": row["checksum_sha256"],
        "uploaded_by_user_id": row["uploaded_by_user_id"],
        "uploaded_by_username": row["uploaded_by_username"],
        "uploaded_by_name": row["uploaded_by_name"],
        "uploaded_at": row["uploaded_at"],
        "processed_at": row["processed_at"],
        "chunk_count": len(chunks),
        "byte_size": int(clean_meta.get("byte_size", 0) or 0),
        "page_count": int(clean_meta.get("page_count", 1) or 1),
        "char_count": int(clean_meta.get("char_count", len(source_text)) or len(source_text)),
        "indexing_state": str(clean_meta.get("indexing_state") or ("indexed" if status_val == "active" else status_val)),
        "processing_error": clean_meta.get("error"),
        "embedding_model": clean_meta.get("embedding_model"),
        "embedding_dim": clean_meta.get("embedding_dim"),
        "injection_flagged_chunks": int(clean_meta.get("injection_flagged_chunks", 0) or 0),
        "quarantined_chunks": int(clean_meta.get("quarantined_chunks", 0) or 0),
        "source_content": source_text,
        "metadata": clean_meta,
        "chunks": chunks,
    }


def upgrade_placeholder_seed_documents(conn: Any) -> Dict[str, Any]:
    """Non-destructively upgrade ONLY the 3 stub seed documents (never touches real user-uploaded documents!)."""
    upgraded: List[Dict[str, Any]] = []
    skipped: List[str] = []
    pg = is_postgres_connection(conn)

    for spath, (eff_from, full_markdown) in BASELINE_RAG_POLICY_CONTENT.items():
        doc = conn.execute(
            "SELECT document_id, title, source_content, version_label FROM company_documents WHERE storage_path = ?",
            (spath,),
        ).fetchone()
        if not doc:
            continue
        doc_id = int(doc["document_id"])
        existing_chunks = conn.execute(
            "SELECT chunk_id, content, embedding_model, embedding_dim FROM document_chunks WHERE document_id = ? ORDER BY chunk_index ASC",
            (doc_id,),
        ).fetchall()

        is_stub = (
            not (doc["source_content"] or "").strip()
            and (
                len(existing_chunks) == 0
                or (
                    len(existing_chunks) == 1
                    and len(str(existing_chunks[0]["content"] or "")) < 220
                    and "đã được nạp vào kho tri thức RAG" in str(existing_chunks[0]["content"] or "")
                )
            )
        )
        missing_vectors = any(r["embedding_dim"] is None for r in existing_chunks)

        if is_stub:
            if pg:
                conn.execute(
                    """
                    UPDATE public.company_documents
                    SET source_content = ?, effective_from = COALESCE(effective_from, CAST(? AS DATE)),
                        visibility = COALESCE(visibility, 'all'), is_current = 1
                    WHERE document_id = ?
                    """,
                    (full_markdown.strip(), eff_from, doc_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE company_documents
                    SET source_content = ?, effective_from = COALESCE(effective_from, ?),
                        visibility = COALESCE(visibility, 'all'), is_current = 1
                    WHERE document_id = ?
                    """,
                    (full_markdown.strip(), eff_from, doc_id),
                )
            res = reindex_rag_document_real(conn, doc_id, actor_user_id=None)
            upgraded.append(
                {
                    "document_id": doc_id,
                    "title": doc["title"],
                    "chunk_count": res["chunk_count"],
                    "embedding_model": res["embedding_model"],
                }
            )
        elif missing_vectors and (doc["source_content"] or "").strip():
            res = reindex_rag_document_real(conn, doc_id, actor_user_id=None)
            upgraded.append(
                {
                    "document_id": doc_id,
                    "title": doc["title"],
                    "chunk_count": res["chunk_count"],
                    "embedding_model": res["embedding_model"],
                }
            )
        else:
            skipped.append(spath)

    return {"upgraded": upgraded, "skipped": skipped}


_BOILERPLATE_LINE_PATTERNS = (
    r"^đơn\s+vị\s+ban\s+hành\s*:",
    r"^mã\s+tài\s+liệu\s*:",
    r"^phạm\s+vi\s+áp\s+dụng\s*:",
    r"^lưu\s+ý\s+khi\s+dùng\s+làm\s+dữ\s+liệu\s+rag\s*:",
    r"^quan\s+trọng\s*:\s*đây\s+là\s+bản\s+dự\s+thảo",
    r"^chương\s+[ivx]+\.",
    r"^phiên\s+bản\s*:\s*1\.0",
)


def _extract_clean_policy_points(chunk: Dict[str, Any]) -> List[str]:
    """Extract clean, non-boilerplate factual points from a chunk (never dumps raw metadata headers/footers)."""
    raw = str(chunk.get("sanitized_content") or chunk.get("content") or "").replace("\r\n", "\n").replace("\r", "\n")
    doc_title_l = str(chunk.get("document_title") or chunk.get("title") or "").strip().lower()
    section_l = str(chunk.get("section_title") or "").strip().lower()
    chunk_title_l = str(chunk.get("chunk_title") or "").strip().lower()

    points: List[str] = []
    for raw_line in raw.split("\n"):
        line = re.sub(r"^\s*[-•*]\s+", "", raw_line).strip()
        if not line:
            continue
        low = line.lower()
        if low in (doc_title_l, section_l, chunk_title_l):
            continue
        if re.match(r"^điều\s+\d+\s*[.:]", low) and len(line) <= 100:
            continue
        if any(re.search(pat, low) for pat in _BOILERPLATE_LINE_PATTERNS):
            continue
        points.append(line)

    if not points and raw.strip():
        points.append(raw.strip().split("\n")[0])
    return points


def _line_token_set(text: str) -> set[str]:
    return {
        t
        for t in tokenize_vietnamese_for_rag(text)
        if not t.startswith(("bg:", "vbg:", "vn:")) and len(t) >= 2
    }


def _inline_citation_tag(ch: Dict[str, Any], idx: int) -> str:
    """Build clean inline citation tag: [HR-POL-001, Điều 4] for HR policy docs, or [DOC-idx] for legacy docs."""
    doc_code = str(ch.get("document_code") or "").strip()
    article = str(ch.get("article") or "").strip()
    rule_code = str(ch.get("rule_code") or "").strip()
    if doc_code:
        if article:
            return f"[{doc_code}, {article}]"
        if rule_code:
            return f"[{doc_code}, {rule_code}]"
        return f"[{doc_code}]"
    return f"[DOC-{idx}]"


def _compact_basis_label(ch: Dict[str, Any], idx: int) -> str:
    doc_code = str(ch.get("document_code") or "").strip()
    article = str(ch.get("article") or "").strip()
    rule_code = str(ch.get("rule_code") or "").strip()
    if doc_code:
        if article:
            return f"{doc_code}, {article}"
        if rule_code:
            return f"{doc_code}, {rule_code}"
        return doc_code
    title = str(ch.get("title") or "Tài liệu nội bộ").strip()
    return f"[DOC-{idx}] {title}"


def _extract_numeric_anchors(text: str) -> set[str]:
    return set(re.findall(r"\b\d+(?:[:.,]\d+)?\b", text or ""))


def _are_policy_points_overlapping(
    text_a: str,
    toks_a: set[str],
    text_b: str,
    toks_b: set[str],
) -> bool:
    """Detect duplicate/overlapping policy statements across multiple chunks so facts are stated once with all sources."""
    if not toks_a or not toks_b:
        return False
    inter = toks_a & toks_b
    if not inter:
        return False
    nums_a = _extract_numeric_anchors(text_a)
    nums_b = _extract_numeric_anchors(text_b)
    # Never merge two points if one carries quantitative facts/limits the other lacks!
    if nums_a != nums_b:
        # Allow merge ONLY if both describe the exact same core time window (e.g. 08:00–17:00 or 12:00–13:00)
        if {"08:00", "17:00"}.issubset(nums_a) and {"08:00", "17:00"}.issubset(nums_b):
            return True
        if {"12:00", "13:00"}.issubset(nums_a) and {"12:00", "13:00"}.issubset(nums_b):
            return True
        return False

    jaccard = len(inter) / max(1, len(toks_a | toks_b))
    if jaccard >= 0.52:
        return True
    containment = len(inter) / max(1, min(len(toks_a), len(toks_b)))
    if len(inter) >= 4 and containment >= 0.70:
        return True
    if nums_a and "8" in nums_a and "giờ" in text_a.lower() and "giờ" in text_b.lower():
        if not ({"48", "105", "4", "0,5"} & (nums_a | nums_b)):
            return True
    return False


def _estimate_query_detail_level(question: str) -> str:
    """Classify query complexity: 'simple' (~50-100w), 'normal' (~80-150w), or 'detailed' (richer)."""
    q_low = (question or "").strip().lower()
    if any(
        k in q_low
        for k in (
            "chi tiết",
            "giải thích",
            "quy trình",
            "trình tự",
            "từng bước",
            "r1–r8",
            "r1-r8",
            "r1 đến r8",
            "gồm những loại nào",
            "gồm những gì",
            "các hình thức",
            "xử lý kỷ luật",
        )
    ):
        return "detailed"
    word_count = len([w for w in q_low.split() if w])
    if word_count <= 11:
        return "simple"
    return "normal"


def _build_single_draft_notice(has_draft_sources: bool, has_proposed_values: bool) -> str:
    """Return exactly ONE concise draft/proposed safety notice (never repeated across multiple paragraphs)."""
    if has_draft_sources and has_proposed_values:
        return (
            "> **Lưu ý DỰ THẢO:** Nội dung trích từ tài liệu dự thảo (chưa phải quy định chính thức); "
            "các giá trị có dấu `[*]` là đề xuất cần Công ty xác nhận và không làm thay đổi logic chấm công/tính lương hiện hành."
        )
    if has_draft_sources:
        return (
            "> **Lưu ý DỰ THẢO:** Nội dung trích từ tài liệu dự thảo tham khảo, chưa phải quy định chính thức đã ban hành "
            "và không làm thay đổi logic chấm công/tính lương hiện hành."
        )
    if has_proposed_values:
        return (
            "> **Lưu ý đề xuất `[*]`:** Các giá trị có dấu `[*]` là đề xuất cần Ban lãnh đạo/Phòng Nhân sự xác nhận trước khi áp dụng chính thức."
        )
    return ""


def _format_grounded_rag_answer(
    chunks: List[Dict[str, Any]],
    citations: List[Dict[str, Any]],
    question: str = "",
    query_mode: str = "specific",
    overview_label: Optional[str] = None,
    suggested_followups: Optional[List[str]] = None,
    has_draft_sources: bool = False,
    has_proposed_values: bool = False,
) -> str:
    """Build a concise, deduplicated, grounded policy answer with inline citations and a single draft notice.

    Never copies full raw chunks verbatim; keeps answers compact (simple: ~50-100w, normal: ~80-150w,
    detailed: complete without truncating critical rules) and preserves all supporting sources.
    """
    is_hr_policy_store = any(ch.get("source_store") == "hr_attendance_copilot_documents" for ch in chunks)
    single_notice = _build_single_draft_notice(has_draft_sources, has_proposed_values)

    # 0. Preserve legacy company_documents formatting 100% untouched for existing Phase 2/3 & Sprint 4 suites
    if not is_hr_policy_store:
        excerpt_lines: List[str] = []
        for idx, ch in enumerate(chunks[:3], start=1):
            sec = ch.get("section_title") or ch.get("title")
            body = str(ch.get("sanitized_content") or ch.get("content") or "").strip()
            excerpt_lines.append(f"- **[DOC-{idx}] {ch['title']} ({ch.get('version_label') or 'v1.0'}) — {sec}:**\n  {body}")
        cit_footer = format_rag_citations_markdown(citations[:3])
        legacy_parts = ["Căn cứ tài liệu nội bộ hiện hành:", "\n\n".join(excerpt_lines)]
        if single_notice:
            legacy_parts.append(single_notice)
        if cit_footer:
            legacy_parts.append(cit_footer)
        return "\n\n".join(legacy_parts)

    # 1. Overview mode: concise grouped summary across relevant policy documents + drill-down follow-ups
    if query_mode == "overview" and is_hr_policy_store:
        heading = overview_label or "Tổng quan quy định nhân sự"
        group_lines: List[str] = []
        seen_group_points: List[tuple[str, set[str]]] = []
        basis_items: List[str] = []

        for idx, ch in enumerate(chunks[:4], start=1):
            title = str(ch.get("document_title") or ch.get("title") or "Tài liệu nhân sự")
            tag = _inline_citation_tag(ch, idx)
            basis = _compact_basis_label(ch, idx)
            if basis not in basis_items:
                basis_items.append(basis)

            pts = _extract_clean_policy_points(ch)
            picked = ""
            for p in pts:
                p_toks = _line_token_set(p)
                if any(_are_policy_points_overlapping(p, p_toks, prev_txt, prev_toks) for prev_txt, prev_toks in seen_group_points):
                    continue
                seen_group_points.append((p, p_toks))
                picked = p
                break
            summary_txt = picked or str(ch.get("section_title") or title)
            if len(summary_txt) > 190:
                summary_txt = summary_txt[:187].rstrip() + "..."
            group_lines.append(f"- **{title}** {tag}: {summary_txt}")

        parts: List[str] = [f"### {heading}", "\n".join(group_lines)]
        if suggested_followups:
            fu_lines = "\n".join(f"- {q}" for q in suggested_followups[:4])
            parts.append(f"**Gợi ý tìm hiểu sâu hơn:**\n{fu_lines}")
        if basis_items:
            parts.append(f"**Căn cứ:** {'; '.join(basis_items)}.")
        if single_notice:
            parts.append(single_notice)
        return "\n\n".join(parts)

    # 2. Specific mode: extract focused, deduplicated key points with inline citations
    detail_level = _estimate_query_detail_level(question)
    q_all_tokens = set(tokenize_vietnamese_for_rag(question))
    q_tokens = _line_token_set(question)
    q_bigrams = {t for t in q_all_tokens if t.startswith(("bg:", "vbg:"))}
    scored_items: List[Dict[str, Any]] = []
    for idx, ch in enumerate(chunks[:3], start=1):
        pts = _extract_clean_policy_points(ch)
        tag = _inline_citation_tag(ch, idx)
        basis = _compact_basis_label(ch, idx)
        is_rule_list = any(re.match(r"^R[1-8]\s*:", p) for p in pts)
        for pos, p in enumerate(pts):
            p_all = set(tokenize_vietnamese_for_rag(p))
            p_toks = _line_token_set(p)
            p_bigrams = {t for t in p_all if t.startswith(("bg:", "vbg:"))}
            overlap = len(q_tokens & p_toks) if q_tokens else 0
            bg_overlap = len(q_bigrams & p_bigrams) if q_bigrams else 0
            rank_bonus = (4 - idx) * 1.1 + (0.4 if pos == 0 else 0.0) + (2.5 if is_rule_list else 0.0)
            scored_items.append(
                {
                    "text": p,
                    "tokens": p_toks,
                    "tag": tag,
                    "basis": basis,
                    "order": (idx, pos),
                    "score": overlap * 3.0 + bg_overlap * 4.5 + rank_bonus,
                    "is_rule_list": is_rule_list,
                }
            )

    # Deduplicate overlapping points across chunks while retaining ALL supporting source tags!
    merged: List[Dict[str, Any]] = []
    for item in scored_items:
        dup_target = None
        for existing in merged:
            if _are_policy_points_overlapping(item["text"], item["tokens"], existing["text"], existing["tokens"]):
                dup_target = existing
                break
        if dup_target is not None:
            if item["tag"] not in dup_target["tags"]:
                dup_target["tags"].append(item["tag"])
            if item["basis"] not in dup_target["bases"]:
                dup_target["bases"].append(item["basis"])
            # Prefer the richer/more specific phrasing if lengths differ mildly, keeping both tags
            if item["score"] > dup_target["score"]:
                dup_target["score"] = item["score"]
        else:
            merged.append(
                {
                    "text": item["text"],
                    "tokens": item["tokens"],
                    "tags": [item["tag"]],
                    "bases": [item["basis"]],
                    "order": item["order"],
                    "score": item["score"],
                    "is_rule_list": item["is_rule_list"],
                }
            )

    has_rule_list = any(m["is_rule_list"] for m in merged)
    if not is_hr_policy_store:
        max_points = max(12, len(merged))
    elif has_rule_list:
        max_points = 10
    elif detail_level == "simple":
        max_points = 4
    elif detail_level == "normal":
        max_points = 5
    else:
        max_points = 7

    if len(merged) > max_points:
        top_selected = sorted(merged, key=lambda x: (-x["score"], x["order"]))[:max_points]
        top_selected.sort(key=lambda x: x["order"])
    else:
        top_selected = merged

    # Collect ONLY the supporting bases actually used in the selected points (never cite unrelated chunks)
    used_bases: List[str] = []
    for m in top_selected:
        for b in m["bases"]:
            if b not in used_bases:
                used_bases.append(b)

    bullet_lines = [f"- {m['text']} {' '.join(m['tags'])}" for m in top_selected]
    parts = ["\n".join(bullet_lines)]

    if is_hr_policy_store:
        if used_bases:
            parts.append(f"**Căn cứ:** {'; '.join(used_bases)}.")
        if single_notice:
            parts.append(single_notice)
    else:
        cit_footer = format_rag_citations_markdown(citations[:5])
        if single_notice:
            parts.append(single_notice)
        if cit_footer:
            parts.append(cit_footer)

    return "\n\n".join(parts)


def query_rag_knowledge(
    conn: Any,
    user: AuthenticatedUser,
    question: str,
    mode: str = "hybrid",
    top_k: int = 5,
    as_of_date: Optional[str] = None,
    document_type: Optional[str] = None,
    allow_offline_fallback: bool = True,
    override_embedding_provider: Optional[str] = None,
    hr_policy_embedding_provider: Optional[EmbeddingProvider] = None,
    hr_policy_document_id: Optional[str] = None,
    hr_policy_match_threshold: Optional[float] = None,
) -> Dict[str, Any]:
    """Unified RAG Service interface (strictly fault-isolated & RBAC-enforced).

    Retrieval priority:
    1. When `public.hr_attendance_copilot_documents` has 768-d embeddings AND a Gemini 768-d embedding provider
       is configured (or injected in tests), retrieves via `match_hr_attendance_copilot_documents()`.
    2. Otherwise falls back cleanly to existing `company_documents` / `document_chunks` HybridRetriever so legacy
       documents and offline environments keep working without disruption.
    """
    allowed_vis = get_allowed_visibilities(user)
    if not allowed_vis:
        return {
            "status": "blocked",
            "mode": mode,
            "sufficient_evidence": False,
            "reason": "Tài khoản của bạn không được cấp quyền truy vấn tài liệu nghiệp vụ nhân sự qua RAG.",
            "answer": "Tài khoản của bạn không được cấp quyền truy vấn tài liệu nghiệp vụ nhân sự qua RAG.",
            "embedding_model": None,
            "offline_fallback": False,
            "chunks": [],
            "citations": [],
            "untrusted_context_block": "",
            "has_draft_sources": False,
            "has_proposed_values": False,
            "quarantined_injections": 0,
            "metrics": {"bm25_ms": 0.0, "vector_ms": 0.0, "total_ms": 0.0, "candidate_count": 0},
        }

    # 1. Try HR Policy pgvector store (`public.hr_attendance_copilot_documents` + `match_hr_attendance_copilot_documents()`)
    # ONLY when the table exists with embedded chunks AND a 768-d Gemini embedding provider is ready (or injected).
    try:
        use_hr_policy_store = (
            document_type is None
            and as_of_date is None
            and override_embedding_provider is None
            and has_ready_hr_policy_store(conn)
        )
        if use_hr_policy_store:
            hr_provider = (
                hr_policy_embedding_provider
                if hr_policy_embedding_provider is not None
                else get_hr_policy_gemini_embedding_provider()
            )
            if hr_provider is not None:
                hr_ret = retrieve_hr_policy_chunks(
                    conn=conn,
                    query=question,
                    embedding_provider=hr_provider,
                    top_k=max(1, min(int(top_k), 10)),
                    match_threshold=hr_policy_match_threshold,
                    document_id=hr_policy_document_id,
                )
                if not hr_ret["sufficient_evidence"]:
                    return {
                        **hr_ret,
                        "answer": hr_ret["reason"],
                        "citations": [],
                        "untrusted_context_block": "",
                    }
                chunks = hr_ret["chunks"]
                citations = build_rag_citations(chunks, retrieval_mode=hr_ret["retrieval_mode"])
                context_block = wrap_untrusted_rag_context(chunks)
                grounded_answer = _format_grounded_rag_answer(
                    chunks=chunks,
                    citations=citations,
                    question=question,
                    query_mode=str(hr_ret.get("query_mode") or "specific"),
                    overview_label=hr_ret.get("overview_label"),
                    suggested_followups=hr_ret.get("suggested_followups"),
                    has_draft_sources=bool(hr_ret.get("has_draft_sources")),
                    has_proposed_values=bool(hr_ret.get("has_proposed_values")),
                )
                return {
                    **hr_ret,
                    "answer": grounded_answer,
                    "citations": citations,
                    "untrusted_context_block": context_block,
                }
    except Exception as exc:
        if is_postgres_connection(conn):
            try:
                conn.rollback()
            except Exception:
                pass
        return {
            "status": "error",
            "mode": "pgvector_match_hr_documents",
            "sufficient_evidence": False,
            "answer": "Hệ thống tra cứu tài liệu chính sách nhân sự (RAG) đang gặp lỗi tạm thời; dữ liệu SQL chấm công vẫn hoạt động bình thường.",
            "error_detail": str(exc),
            "embedding_model": None,
            "offline_fallback": False,
            "chunks": [],
            "citations": [],
            "untrusted_context_block": "",
            "has_draft_sources": False,
            "has_proposed_values": False,
            "quarantined_injections": 0,
            "metrics": {"bm25_ms": 0.0, "vector_ms": 0.0, "total_ms": 0.0, "candidate_count": 0},
        }

    # 2. Existing company_documents / document_chunks HybridRetriever (100% preserved)
    try:
        ret = _RETRIEVER.retrieve(
            conn=conn,
            user=user,
            query=question,
            mode=mode,
            top_k=max(1, min(int(top_k), 15)),
            as_of_date=as_of_date,
            document_type=document_type,
            allow_offline_fallback=allow_offline_fallback,
            override_embedding_provider=override_embedding_provider,
        )
    except Exception as exc:
        if is_postgres_connection(conn):
            try:
                conn.rollback()
            except Exception:
                pass
        return {
            "status": "error",
            "mode": mode,
            "sufficient_evidence": False,
            "answer": "Hệ thống tra cứu tài liệu RAG đang gặp lỗi tạm thời; dữ liệu SQL chấm công vẫn hoạt động bình thường.",
            "error_detail": str(exc),
            "embedding_model": None,
            "offline_fallback": False,
            "chunks": [],
            "citations": [],
            "untrusted_context_block": "",
            "has_draft_sources": False,
            "has_proposed_values": False,
            "quarantined_injections": 0,
            "metrics": {"bm25_ms": 0.0, "vector_ms": 0.0, "total_ms": 0.0, "candidate_count": 0},
        }

    if ret["status"] == "blocked":
        return {
            **ret,
            "answer": ret["reason"],
            "citations": [],
            "untrusted_context_block": "",
            "has_draft_sources": False,
            "has_proposed_values": False,
        }

    if not ret["sufficient_evidence"]:
        return {
            **ret,
            "answer": ret["reason"],
            "citations": [],
            "untrusted_context_block": "",
            "has_draft_sources": False,
            "has_proposed_values": False,
        }

    chunks = ret["chunks"]
    citations = build_rag_citations(chunks, retrieval_mode=ret["mode"])
    context_block = wrap_untrusted_rag_context(chunks)
    has_draft = any(bool(c.get("is_draft")) for c in citations)
    has_proposed = any(bool(c.get("has_proposed_values")) for c in citations)
    grounded_answer = _format_grounded_rag_answer(
        chunks=chunks,
        citations=citations,
        question=question,
        query_mode="specific",
        has_draft_sources=has_draft,
        has_proposed_values=has_proposed,
    )

    return {
        **ret,
        "answer": grounded_answer,
        "citations": citations,
        "untrusted_context_block": context_block,
        "has_draft_sources": has_draft,
        "has_proposed_values": has_proposed,
    }
