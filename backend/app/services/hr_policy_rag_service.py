from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from app.core.config import settings
from app.db.connection import is_postgres_connection
from app.services.rag_embeddings import (
    EmbeddingDimensionMismatchError,
    EmbeddingProvider,
    EmbeddingProviderError,
    HR_POLICY_EMBEDDING_DIM,
    cosine_similarity,
    get_hr_policy_gemini_embedding_provider,
    json_to_vector,
    resolve_gemini_embedding_model,
    tokenize_vietnamese_for_rag,
    vector_to_json,
    vector_to_pg_literal,
)
from app.services.rag_security import scan_text_for_prompt_injection

HR_POLICY_TABLE_NAME = "hr_attendance_copilot_documents"
HR_POLICY_QUALIFIED_TABLE = "public.hr_attendance_copilot_documents"
HR_POLICY_MATCH_FUNCTION = "public.match_hr_attendance_copilot_documents"
HR_POLICY_REQUIRED_DIM = HR_POLICY_EMBEDDING_DIM  # Fixed at vector(768); never auto-mutated.
VALID_HR_POLICY_DOCUMENT_CODES = (
    "HR-POL-001",
    "HR-ATT-001",
    "HR-LEA-001",
    "HR-ALR-001",
    "HR-OT-001",
    "HR-BUNDLE-001",
)
DRAFT_STATUS_MARKER = "DỰ THẢO"


def _parse_metadata(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return {}
    return {}


def _stable_numeric_doc_id(doc_code: str, fallback_row_id: int) -> int:
    """Stable positive integer ID derived from document_id code for backward-compatible API/UI types."""
    if not doc_code:
        return int(fallback_row_id)
    digest = hashlib.blake2b(doc_code.encode("utf-8"), digest_size=4).digest()
    return 100000 + (int.from_bytes(digest, "big") % 899999)


def format_article_label(article_val: Any) -> Optional[str]:
    if article_val is None or article_val == "":
        return None
    s = str(article_val).strip()
    if not s:
        return None
    if re.match(r"^điều\s+\d+", s, flags=re.IGNORECASE):
        return s
    if s.isdigit():
        return f"Điều {s}"
    return s


def format_version_label(version_val: Any) -> str:
    raw = str(version_val or "").strip()
    if not raw:
        return "v1.0"
    if raw.lower().startswith("v"):
        return raw
    return f"v{raw}"


def build_hr_policy_embedding_text(content: str, metadata: Dict[str, Any]) -> str:
    """Compose contextual text for Gemini document embedding without modifying stored DB content."""
    body = (content or "").strip()
    doc_title = str(metadata.get("document_title") or "").strip()
    doc_code = str(metadata.get("document_id") or "").strip()
    chapter = str(metadata.get("chapter") or "").strip()
    rule_code = str(metadata.get("rule_code") or "").strip()
    article_label = format_article_label(metadata.get("article"))

    header_parts: List[str] = []
    if doc_title and doc_code:
        header_parts.append(f"{doc_title} ({doc_code})")
    elif doc_title:
        header_parts.append(doc_title)
    elif doc_code:
        header_parts.append(doc_code)

    if chapter and chapter.lower() not in body.lower():
        header_parts.append(chapter)
    if article_label and article_label.lower() not in body.lower():
        header_parts.append(article_label)
    if rule_code and rule_code.lower() not in body.lower():
        header_parts.append(f"Quy tắc {rule_code}")

    if header_parts:
        return f"{' | '.join(header_parts)}\n{body}"
    return body


def validate_embedding_vector(
    vec: Sequence[float],
    expected_dim: int = HR_POLICY_REQUIRED_DIM,
    model_name: str = "",
) -> List[float]:
    """Validate finite numeric vector with exact dimensionality (never silently alters dimension)."""
    arr = np.asarray(vec, dtype=np.float64)
    if arr.ndim != 1 or arr.size == 0:
        raise EmbeddingProviderError("Vector embedding rỗng hoặc sai cấu trúc 1 chiều.")
    if not np.all(np.isfinite(arr)):
        raise EmbeddingProviderError("Vector embedding chứa giá trị không hợp lệ (NaN/Inf).")
    if int(arr.shape[0]) != int(expected_dim):
        raise EmbeddingDimensionMismatchError(
            f"Vector embedding từ model '{model_name or 'unknown'}' có {int(arr.shape[0])} chiều, "
            f"không khớp với yêu cầu {int(expected_dim)} chiều của bảng {HR_POLICY_QUALIFIED_TABLE} "
            f"(embedding vector({int(expected_dim)})). Không tự ý đổi dimension."
        )
    return [round(float(x), 6) for x in arr.tolist()]


def normalize_hr_policy_chunk(
    row_id: int,
    content: str,
    metadata_raw: Any,
    similarity: float,
) -> Optional[Dict[str, Any]]:
    """Normalize a row returned by match_hr_attendance_copilot_documents() with full metadata & prompt-injection scan."""
    meta = _parse_metadata(metadata_raw)
    raw_content = str(content or "").strip()
    scan = scan_text_for_prompt_injection(raw_content)
    if scan["quarantined"] or not scan["sanitized_text"]:
        return None

    doc_code = str(meta.get("document_id") or "").strip()
    doc_title = str(meta.get("document_title") or meta.get("title") or "Tài liệu nhân sự").strip()
    doc_version = str(meta.get("document_version") or "1.0").strip()
    doc_status = str(meta.get("document_status") or "").strip()
    article_num = meta.get("article")
    article_label = format_article_label(article_num)
    chapter = str(meta.get("chapter") or "").strip() or None
    rule_code = str(meta.get("rule_code") or "").strip() or None
    chunk_title = str(meta.get("title") or "").strip() or (article_label or doc_title)
    chunk_code = str(meta.get("chunk_id") or f"row-{row_id}").strip()
    source_file = str(meta.get("source_file") or "").strip() or None
    has_proposed = bool(meta.get("has_proposed_values")) or ("[*]" in raw_content)

    # Build clean human-readable section_title without duplicating "Điều X"
    section_title = chunk_title
    if article_label and article_label.lower() not in section_title.lower():
        section_title = f"{article_label} – {section_title}"
    if rule_code and rule_code.lower() not in section_title.lower():
        section_title = f"{section_title} ({rule_code})"

    sim_val = round(float(similarity), 4)
    return {
        "chunk_id": int(row_id),
        "chunk_code": chunk_code,
        "document_id": _stable_numeric_doc_id(doc_code, int(row_id)),
        "document_code": doc_code or None,
        "document_title": doc_title,
        "title": doc_title,
        "document_version": doc_version,
        "version_label": format_version_label(doc_version),
        "document_status": doc_status or None,
        "is_draft": doc_status.upper() == DRAFT_STATUS_MARKER,
        "article": article_label,
        "article_number": article_num,
        "article_ref": article_label or rule_code,
        "chapter": chapter,
        "rule_code": rule_code,
        "chunk_title": chunk_title,
        "section_title": section_title,
        "has_proposed_values": has_proposed,
        "source_file": source_file,
        "content": raw_content,
        "sanitized_content": scan["sanitized_text"],
        "injection_flagged": bool(scan["flagged"]),
        "similarity": sim_val,
        "vector_score": sim_val,
        "bm25_score": 0.0,
        "rrf_score": sim_val,
        "score": sim_val,
        "page_number": None,
        "effective_from": None,
        "effective_to": None,
        "visibility": "all",
        "source_store": HR_POLICY_TABLE_NAME,
        "metadata": meta,
    }


def _safe_pg_rollback(conn: Any) -> None:
    if is_postgres_connection(conn):
        try:
            conn.rollback()
        except Exception:
            pass


def inspect_hr_policy_store(conn: Any) -> Dict[str, Any]:
    """Read-only inspection of public.hr_attendance_copilot_documents, pgvector, and match function.

    Never modifies schema or rows.
    """
    pg = is_postgres_connection(conn)
    report: Dict[str, Any] = {
        "is_postgres": pg,
        "table_name": HR_POLICY_QUALIFIED_TABLE if pg else HR_POLICY_TABLE_NAME,
        "match_function": HR_POLICY_MATCH_FUNCTION if pg else "match_hr_attendance_copilot_documents",
        "required_dimension": HR_POLICY_REQUIRED_DIM,
        "configured_embedding_model": resolve_gemini_embedding_model(),
        "pgvector_installed": False,
        "pgvector_version": None,
        "pgvector_schema": None,
        "table_exists": False,
        "embedding_column_type": None,
        "embedding_dim_detected": None,
        "total_chunks": 0,
        "embedded_chunks": 0,
        "missing_embedding_chunks": 0,
        "match_function_exists": False,
        "match_function_arguments": None,
        "match_function_return_type": None,
        "document_breakdown": [],
        "ready_for_vector_search": False,
    }

    if pg:
        try:
            ext = conn.execute(
                """
                SELECT e.extname, e.extversion, n.nspname
                FROM pg_extension e
                JOIN pg_namespace n ON n.oid = e.extnamespace
                WHERE e.extname = 'vector'
                """
            ).fetchone()
            if ext:
                report["pgvector_installed"] = True
                report["pgvector_version"] = str(ext["extversion"])
                report["pgvector_schema"] = str(ext["nspname"])
        except Exception:
            _safe_pg_rollback(conn)

        try:
            col = conn.execute(
                """
                SELECT
                    c.relname,
                    pg_catalog.format_type(a.atttypid, a.atttypmod) AS formatted_type
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                LEFT JOIN pg_attribute a
                    ON a.attrelid = c.oid
                    AND a.attname = 'embedding'
                    AND a.attnum > 0
                    AND NOT a.attisdropped
                WHERE n.nspname = 'public' AND c.relname = 'hr_attendance_copilot_documents'
                """
            ).fetchone()
            if col:
                report["table_exists"] = True
                fmt_type = str(col["formatted_type"] or "").strip()
                report["embedding_column_type"] = fmt_type or None
                m_dim = re.search(r"vector\((\d+)\)", fmt_type, flags=re.IGNORECASE)
                if m_dim:
                    report["embedding_dim_detected"] = int(m_dim.group(1))
        except Exception:
            _safe_pg_rollback(conn)

        try:
            fn = conn.execute(
                """
                SELECT
                    pg_get_function_identity_arguments(p.oid) AS args,
                    pg_get_function_result(p.oid) AS ret
                FROM pg_proc p
                JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = 'public' AND p.proname = 'match_hr_attendance_copilot_documents'
                LIMIT 1
                """
            ).fetchone()
            if fn:
                report["match_function_exists"] = True
                report["match_function_arguments"] = str(fn["args"] or "")
                report["match_function_return_type"] = str(fn["ret"] or "")
        except Exception:
            _safe_pg_rollback(conn)

        if report["table_exists"]:
            try:
                cnt = conn.execute(
                    """
                    SELECT
                        COUNT(*) AS total_chunks,
                        COUNT(embedding) AS embedded_chunks,
                        SUM(CASE WHEN embedding IS NULL THEN 1 ELSE 0 END) AS missing_chunks
                    FROM public.hr_attendance_copilot_documents
                    """
                ).fetchone()
                if cnt:
                    report["total_chunks"] = int(cnt["total_chunks"] or 0)
                    report["embedded_chunks"] = int(cnt["embedded_chunks"] or 0)
                    report["missing_embedding_chunks"] = int(cnt["missing_chunks"] or 0)

                breakdown_rows = conn.execute(
                    """
                    SELECT
                        COALESCE(metadata->>'document_id', '') AS document_id,
                        COALESCE(metadata->>'document_title', '') AS document_title,
                        COALESCE(metadata->>'document_status', '') AS document_status,
                        COUNT(*) AS total_chunks,
                        COUNT(embedding) AS embedded_chunks
                    FROM public.hr_attendance_copilot_documents
                    GROUP BY 1, 2, 3
                    ORDER BY 1 ASC
                    """
                ).fetchall()
                report["document_breakdown"] = [
                    {
                        "document_id": str(r["document_id"]),
                        "document_title": str(r["document_title"]),
                        "document_status": str(r["document_status"]),
                        "total_chunks": int(r["total_chunks"] or 0),
                        "embedded_chunks": int(r["embedded_chunks"] or 0),
                    }
                    for r in breakdown_rows
                ]
            except Exception:
                _safe_pg_rollback(conn)
    else:
        # SQLite read-only inspection (for local unit/integration tests only)
        try:
            tbl = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
                (HR_POLICY_TABLE_NAME,),
            ).fetchone()
            if tbl:
                report["table_exists"] = True
                report["embedding_column_type"] = "sqlite_json_vector(768)"
                report["embedding_dim_detected"] = HR_POLICY_REQUIRED_DIM
                report["match_function_exists"] = True  # Emulated in Python for SQLite tests
                rows = conn.execute(
                    f"SELECT id, metadata, embedding FROM {HR_POLICY_TABLE_NAME}"
                ).fetchall()
                report["total_chunks"] = len(rows)
                embedded = sum(1 for r in rows if r["embedding"] is not None and str(r["embedding"]).strip() != "")
                report["embedded_chunks"] = embedded
                report["missing_embedding_chunks"] = len(rows) - embedded
                by_doc: Dict[tuple[str, str, str], Dict[str, Any]] = {}
                for r in rows:
                    m = _parse_metadata(r["metadata"])
                    key = (
                        str(m.get("document_id") or ""),
                        str(m.get("document_title") or ""),
                        str(m.get("document_status") or ""),
                    )
                    entry = by_doc.setdefault(
                        key,
                        {
                            "document_id": key[0],
                            "document_title": key[1],
                            "document_status": key[2],
                            "total_chunks": 0,
                            "embedded_chunks": 0,
                        },
                    )
                    entry["total_chunks"] += 1
                    if r["embedding"] is not None and str(r["embedding"]).strip() != "":
                        entry["embedded_chunks"] += 1
                report["document_breakdown"] = sorted(by_doc.values(), key=lambda x: x["document_id"])
        except Exception:
            pass

    report["ready_for_vector_search"] = bool(
        report["table_exists"]
        and report["match_function_exists"]
        and report["embedded_chunks"] > 0
        and (report["embedding_dim_detected"] in (None, HR_POLICY_REQUIRED_DIM))
    )
    return report


def has_ready_hr_policy_store(conn: Any) -> bool:
    """Fast read-only check whether hr_attendance_copilot_documents exists and has embedded chunks."""
    pg = is_postgres_connection(conn)
    try:
        if pg:
            row = conn.execute(
                """
                SELECT 1
                FROM public.hr_attendance_copilot_documents
                WHERE embedding IS NOT NULL
                LIMIT 1
                """
            ).fetchone()
            return row is not None
        tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (HR_POLICY_TABLE_NAME,),
        ).fetchone()
        if not tbl:
            return False
        row = conn.execute(
            f"SELECT 1 FROM {HR_POLICY_TABLE_NAME} WHERE embedding IS NOT NULL AND TRIM(CAST(embedding AS TEXT)) != '' LIMIT 1"
        ).fetchone()
        return row is not None
    except Exception:
        _safe_pg_rollback(conn)
        return False


def embed_missing_hr_policy_chunks(
    conn: Any,
    embedding_provider: Optional[EmbeddingProvider] = None,
    *,
    batch_size: int = 10,
    limit: Optional[int] = None,
    dry_run: bool = False,
    delay_seconds: float = 0.0,
) -> Dict[str, Any]:
    """Phase B: Idempotent, resumable embedding pipeline for public.hr_attendance_copilot_documents.

    Safety guarantees:
    - Reads ONLY chunks where `embedding IS NULL`.
    - NEVER deletes, truncates, re-chunks, or overwrites valid existing embeddings.
    - Enforces exact 768 vector dimensionality; stops immediately if model is incompatible.
    - Commits per chunk so interrupted runs resume safely without duplicate API calls.
    - Never returns or logs API keys.
    """
    pg = is_postgres_connection(conn)
    table_ref = HR_POLICY_QUALIFIED_TABLE if pg else HR_POLICY_TABLE_NAME
    inspection = inspect_hr_policy_store(conn)

    if not inspection["table_exists"]:
        raise RuntimeError(
            f"Bảng {table_ref} chưa tồn tại. Vui lòng chạy UPLOAD_SUPABASE_HR.sql trên Supabase SQL Editor trước."
        )
    if (
        inspection["embedding_dim_detected"] is not None
        and int(inspection["embedding_dim_detected"]) != HR_POLICY_REQUIRED_DIM
    ):
        raise EmbeddingDimensionMismatchError(
            f"Cột embedding trong {table_ref} có dimension {inspection['embedding_dim_detected']}, "
            f"khác yêu cầu {HR_POLICY_REQUIRED_DIM}. Không tự ý thay đổi dimension."
        )

    pending_rows = conn.execute(
        f"""
        SELECT id, chunk_id, content, metadata
        FROM {table_ref}
        WHERE embedding IS NULL
        ORDER BY id ASC
        """
    ).fetchall()

    if limit is not None and limit > 0:
        pending_rows = pending_rows[: int(limit)]

    summary: Dict[str, Any] = {
        "dry_run": bool(dry_run),
        "table": table_ref,
        "total_chunks_before": int(inspection["total_chunks"]),
        "already_embedded": int(inspection["embedded_chunks"]),
        "pending_selected": len(pending_rows),
        "embedded_now": 0,
        "skipped_existing": int(inspection["embedded_chunks"]),
        "failed_count": 0,
        "failed_chunks": [],
        "embedding_model": resolve_gemini_embedding_model(),
        "embedding_dim": HR_POLICY_REQUIRED_DIM,
    }

    if dry_run or not pending_rows:
        summary["sample_pending_chunk_ids"] = [str(r["chunk_id"]) for r in pending_rows[:10]]
        return summary

    provider = embedding_provider if embedding_provider is not None else get_hr_policy_gemini_embedding_provider(
        output_dimensionality=HR_POLICY_REQUIRED_DIM
    )
    if provider is None:
        raise EmbeddingProviderError(
            "Chưa cấu hình GEMINI_API_KEY hoặc LLM_API_KEY trong biến môi trường backend/.env."
        )
    if int(getattr(provider, "dimension", 0)) != HR_POLICY_REQUIRED_DIM:
        raise EmbeddingDimensionMismatchError(
            f"Embedding provider '{provider.model_name}' đang cấu hình {provider.dimension} chiều, "
            f"không tương thích với vector({HR_POLICY_REQUIRED_DIM}). Không tự ý đổi dimension."
        )

    summary["embedding_model"] = provider.model_name
    safe_batch = max(1, min(int(batch_size), 50))

    for start in range(0, len(pending_rows), safe_batch):
        batch = pending_rows[start : start + safe_batch]
        for row in batch:
            row_id = int(row["id"])
            chunk_code = str(row["chunk_id"] or f"id-{row_id}")
            content = str(row["content"] or "")
            meta = _parse_metadata(row["metadata"])
            embed_input = build_hr_policy_embedding_text(content, meta)

            try:
                vecs = provider.embed_texts([embed_input])
                if not vecs:
                    raise EmbeddingProviderError(f"Chunk {chunk_code} không nhận được vector từ Embedding API.")
                validated = validate_embedding_vector(
                    vecs[0],
                    expected_dim=HR_POLICY_REQUIRED_DIM,
                    model_name=provider.model_name,
                )

                if pg:
                    cur = conn.execute(
                        f"""
                        UPDATE {HR_POLICY_QUALIFIED_TABLE}
                        SET embedding = (?)::extensions.vector
                        WHERE id = ? AND embedding IS NULL
                        """,
                        (vector_to_pg_literal(validated), row_id),
                    )
                else:
                    cur = conn.execute(
                        f"""
                        UPDATE {HR_POLICY_TABLE_NAME}
                        SET embedding = ?
                        WHERE id = ? AND embedding IS NULL
                        """,
                        (vector_to_json(validated), row_id),
                    )
                conn.commit()
                if getattr(cur, "rowcount", 1) > 0:
                    summary["embedded_now"] += 1
                else:
                    summary["skipped_existing"] += 1
            except EmbeddingDimensionMismatchError:
                _safe_pg_rollback(conn)
                raise
            except Exception as exc:
                _safe_pg_rollback(conn)
                summary["failed_count"] += 1
                summary["failed_chunks"].append({"id": row_id, "chunk_id": chunk_code, "error": str(exc)})

            if delay_seconds > 0:
                time.sleep(float(delay_seconds))

    after = inspect_hr_policy_store(conn)
    summary["embedded_total_after"] = int(after["embedded_chunks"])
    summary["remaining_null_after"] = int(after["missing_embedding_chunks"])
    return summary


def infer_hr_policy_document_id(question: str) -> Optional[str]:
    """Detect explicit HR document ID filter ONLY when the user names a document code directly."""
    if not question:
        return None
    m = re.search(r"\b(HR-(?:POL|ATT|LEA|ALR|OT|BUNDLE)-001)\b", question, flags=re.IGNORECASE)
    if m:
        return m.group(1).upper()
    return None


def _metadata_matches_filter(meta: Dict[str, Any], filter_metadata: Dict[str, Any]) -> bool:
    for k, expected in filter_metadata.items():
        if meta.get(k) != expected:
            return False
    return True


_SPECIFIC_POLICY_TOPIC_PATTERN = re.compile(
    r"\b(?:"
    r"giờ\s+làm\s+việc|thời\s+giờ\s+làm\s+việc|ca\s+làm\s+việc|nghỉ\s+trưa|nghỉ\s+giữa\s+ca|"
    r"nghỉ\s+h[ằà]ng\s+tuần|chủ\s+nhật|thứ\s+bảy|thứ\s+7|cuối\s+tuần|ngày\s+nghỉ|"
    r"làm\s+thêm\s+giờ|tăng\s+ca|overtime|\bot\b|"
    r"phép\s+năm|nghỉ\s+ốm|thai\s+sản|việc\s+riêng|không\s+lương|không\s+phép|nghỉ\s+lễ|tết|chuyển\s+phép|hủy\s+đơn|"
    r"đi\s+muộn|về\s+sớm|ân\s+hạn|quên\s+chấm|thiếu\s+chấm|thiết\s+bị\s+lỗi|công\s+tác|từ\s+xa|"
    r"tính\s+công|điều\s+chỉnh\s+bảng\s+công|chốt\s+công|khuôn\s+mặt|bảo\s+mật|"
    r"kỷ\s+luật|sa\s+thải|khiển\s+trách|cách\s+chức|hành\s+vi\s+bị\s+cấm|thời\s+hiệu|"
    r"điều\s+\d+|r[1-8]|bao\s+nhiêu|tối\s+đa|cách\s+tính|quy\s+trình|thủ\s+tục|điều\s+kiện|miễn\s+trừ|"
    r"esop|cổ\s+phiếu|gửi\s+xe|du\s+lịch|phở|sao\s+hỏa"
    r")\b",
    flags=re.IGNORECASE,
)

_OVERVIEW_FOLLOWUPS_ALL = [
    "Công ty quy định giờ làm việc hành chính và nghỉ trưa thế nào?",
    "Nghỉ phép năm được tính như thế nào và quy trình xin nghỉ ra sao?",
    "Làm Chủ Nhật có được tính công không và làm thêm giờ tối đa bao nhiêu giờ?",
    "Bộ quy tắc cảnh báo chấm công R1–R8 gồm những loại nào?",
]

_OVERVIEW_FOLLOWUPS_BY_DOC: Dict[str, List[str]] = {
    "HR-ATT-001": [
        "Ca làm việc hành chính và giờ nghỉ trưa trong Quy chế chấm công quy định thế nào?",
        "Cách tính đủ 1 công và nửa công được quy định ra sao?",
        "Quy định làm thêm giờ và điều chỉnh bảng công như thế nào?",
        "Quên chấm công hoặc thiết bị lỗi thì xử lý ra sao?",
    ],
    "HR-LEA-001": [
        "Nghỉ phép năm được bao nhiêu ngày và cộng thêm thâm niên thế nào?",
        "Quy trình xin nghỉ phép và thời hạn gửi đơn trước ngày nghỉ ra sao?",
        "Quy định nghỉ việc riêng có lương và nghỉ lễ, Tết gồm những ngày nào?",
        "Nghỉ ốm hưởng BHXH và nghỉ không lương cần điều kiện gì?",
    ],
    "HR-POL-001": [
        "Thời giờ làm việc, nghỉ giữa ca và ngày nghỉ hằng tuần quy định thế nào?",
        "Đi muộn, về sớm được tính như thế nào và thời gian ân hạn bao nhiêu phút?",
        "Giới hạn làm thêm giờ tối đa theo tháng và theo năm là bao nhiêu?",
        "Các hình thức xử lý kỷ luật lao động và hành vi bị cấm gồm những gì?",
    ],
    "HR-ALR-001": [
        "Danh sách nhanh 8 loại cảnh báo chấm công R1–R8 là gì?",
        "Điều kiện phát sinh cảnh báo R6 (đi muộn lặp lại) và R7 (tăng ca) là gì?",
        "Những trường hợp nào được miễn trừ cảnh báo chấm công?",
        "Quy trình xử lý cảnh báo chung giữa nhân viên, Trưởng phòng và HR ra sao?",
    ],
}


def detect_policy_overview_scope(question: str) -> Optional[Dict[str, Any]]:
    """Detect broad HR policy overview questions (e.g. 'Quy định công ty', 'Chính sách nhân sự', 'Quy định chấm công').

    Returns None for any specific question asking about a concrete clause, number, day, or rule.
    """
    q_lower = re.sub(r"[?!.,:;]+$", "", (question or "").strip().lower()).strip()
    if not q_lower:
        return None

    # Explicit document code + article or specific topic -> ALWAYS specific retrieval
    if _SPECIFIC_POLICY_TOPIC_PATTERN.search(q_lower):
        return None

    # Document-focused overviews
    if re.search(r"\b(?:quy\s*định|quy\s*chế|chính\s*sách)\s+chấm\s*công\b", q_lower):
        return {
            "scope": "document",
            "document_id": "HR-ATT-001",
            "label": "Tổng quan Quy chế chấm công (HR-ATT-001)",
            "suggested_followups": _OVERVIEW_FOLLOWUPS_BY_DOC["HR-ATT-001"],
        }
    if re.search(r"\b(?:quy\s*định|quy\s*chế|chính\s*sách)\s+nghỉ\s*phép\b", q_lower):
        return {
            "scope": "document",
            "document_id": "HR-LEA-001",
            "label": "Tổng quan Quy định nghỉ phép (HR-LEA-001)",
            "suggested_followups": _OVERVIEW_FOLLOWUPS_BY_DOC["HR-LEA-001"],
        }
    if re.search(r"\bnội\s*quy\s+lao\s*động\b", q_lower):
        return {
            "scope": "document",
            "document_id": "HR-POL-001",
            "label": "Tổng quan Nội quy lao động (HR-POL-001)",
            "suggested_followups": _OVERVIEW_FOLLOWUPS_BY_DOC["HR-POL-001"],
        }
    if re.search(r"\b(?:quy\s*tắc|quy\s*định)\s+cảnh\s*báo(?:\s+chấm\s*công)?\b", q_lower):
        return {
            "scope": "document",
            "document_id": "HR-ALR-001",
            "label": "Tổng quan Quy tắc cảnh báo chấm công (HR-ALR-001)",
            "suggested_followups": _OVERVIEW_FOLLOWUPS_BY_DOC["HR-ALR-001"],
        }

    # Company-wide HR policy overview
    if re.search(
        r"\b(?:quy\s*định\s+(?:của\s+)?công\s*ty|chính\s*sách\s+(?:nhân\s*sự|công\s*ty)|"
        r"quy\s*định\s+nhân\s*sự|nội\s*quy\s+(?:của\s+)?công\s*ty|"
        r"bộ\s+(?:tài\s*liệu|quy\s*định)\s+nhân\s*sự|tài\s*liệu\s+(?:quy\s*định\s+)?nhân\s*sự|"
        r"các\s+(?:quy\s*định|chính\s*sách)\s+(?:của\s+)?(?:công\s*ty|nhân\s*sự))\b",
        q_lower,
    ):
        return {
            "scope": "all",
            "document_id": None,
            "label": "Tổng quan bộ quy định nhân sự",
            "suggested_followups": _OVERVIEW_FOLLOWUPS_ALL,
        }

    return None


def _base_unigram_set(text: str) -> set[str]:
    return {
        t
        for t in tokenize_vietnamese_for_rag(text)
        if not t.startswith(("bg:", "vbg:", "vn:")) and len(t) >= 2
    }


def _token_jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    if not union:
        return 0.0
    return len(a & b) / len(union)


def filter_and_deduplicate_hr_chunks(
    chunks: List[Dict[str, Any]],
    query: str,
    *,
    is_overview: bool = False,
    overview_scope: Optional[str] = None,
    threshold: float = 0.65,
    max_chunks: Optional[int] = None,
    enable_borderline_lexical_check: bool = True,
) -> List[Dict[str, Any]]:
    """Filter low-relevance trailing chunks, suppress boilerplate intros on specific queries, and deduplicate overlapping articles."""
    valid = [ch for ch in chunks if float(ch.get("similarity") or 0.0) >= threshold]
    if not valid:
        return []

    # 1. Overview across all 4 company policy pillars: pick 1 best substantive chunk per distinct document_id
    if is_overview and overview_scope == "all":
        cap = max_chunks or 5
        best_by_doc: Dict[str, Dict[str, Any]] = {}
        doc_order: List[str] = []
        for ch in valid:
            doc_code = str(ch.get("document_code") or f"doc-{ch.get('document_id')}")
            kind = str((ch.get("metadata") or {}).get("kind") or "")
            if doc_code not in best_by_doc:
                best_by_doc[doc_code] = ch
                doc_order.append(doc_code)
            else:
                # Prefer a real article chunk over a boilerplate introduction chunk for the same document
                prev_kind = str((best_by_doc[doc_code].get("metadata") or {}).get("kind") or "")
                if prev_kind == "introduction" and kind != "introduction" and doc_code != "HR-BUNDLE-001":
                    best_by_doc[doc_code] = ch
        return [best_by_doc[d] for d in doc_order[:cap]]

    # 2. Overview for a single document (e.g. 'Quy định chấm công' -> HR-ATT-001): up to 4 distinct key articles
    if is_overview and overview_scope == "document":
        cap = max_chunks or 4
        non_intro_doc = [ch for ch in valid if str((ch.get("metadata") or {}).get("kind") or "") != "introduction"]
        pool = non_intro_doc if len(non_intro_doc) >= 2 else valid
        selected_doc: List[Dict[str, Any]] = []
        seen_keys: set[tuple[str, str, str]] = set()
        for ch in pool:
            key = (
                str(ch.get("document_code") or ""),
                str(ch.get("article") or ch.get("chunk_code") or ""),
                str(ch.get("rule_code") or ""),
            )
            if key in seen_keys:
                continue
            seen_keys.add(key)
            selected_doc.append(ch)
            if len(selected_doc) >= cap:
                break
        return selected_doc

    # 3. Specific question: prune weak trailing chunks, suppress boilerplate introductions, and deduplicate
    top_sim = float(valid[0].get("similarity") or 0.0)

    # Borderline lexical sanity check ONLY in pgvector borderline zone (0.65..0.70) to reject stray out-of-domain hits
    if enable_borderline_lexical_check and threshold >= 0.50 and top_sim < 0.70:
        q_tokens = _base_unigram_set(query)
        if q_tokens:
            top_text = " ".join(
                str(valid[0].get(k) or "")
                for k in ("document_title", "section_title", "sanitized_content")
            )
            if not (q_tokens & _base_unigram_set(top_text)):
                return []

    # Drop generic introduction & boilerplate scope/purpose articles on specific queries when substantive articles exist
    q_low_for_meta = (query or "").lower()
    asks_meta_article = any(
        k in q_low_for_meta
        for k in ("mục đích", "đối tượng áp dụng", "phạm vi áp dụng", "căn cứ pháp lý", "văn bản liên quan")
    )

    def _is_generic_meta_chunk(ch: Dict[str, Any]) -> bool:
        kind = str((ch.get("metadata") or {}).get("kind") or "")
        if kind == "introduction":
            return True
        if asks_meta_article:
            return False
        sec_low = str(ch.get("section_title") or ch.get("chunk_title") or "").lower()
        return any(
            k in sec_low
            for k in ("mục đích và đối tượng áp dụng", "căn cứ pháp lý", "các văn bản liên quan")
        )

    substantive = [ch for ch in valid if not _is_generic_meta_chunk(ch)]
    candidates = valid
    if substantive:
        top_art_sim = float(substantive[0].get("similarity") or 0.0)
        if not _is_generic_meta_chunk(valid[0]) or (top_sim - top_art_sim) <= 0.08:
            candidates = substantive

    best_sim = float(candidates[0].get("similarity") or 0.0)
    if best_sim >= 0.78:
        relative_floor = max(threshold, round(best_sim - 0.065, 4))
    elif best_sim >= 0.70:
        relative_floor = max(threshold, round(best_sim - 0.075, 4))
    else:
        relative_floor = threshold

    cap = min(max_chunks if max_chunks is not None else 3, 3)
    selected_specific: List[Dict[str, Any]] = []
    selected_token_sets: List[set[str]] = []
    seen_article_keys: set[tuple[str, str, str]] = set()

    for ch in candidates:
        sim = float(ch.get("similarity") or 0.0)
        if sim < relative_floor:
            continue

        art_key = (
            str(ch.get("document_code") or ""),
            str(ch.get("article") or ch.get("chunk_code") or ""),
            str(ch.get("rule_code") or ""),
        )
        if art_key in seen_article_keys:
            continue

        body_tokens = _base_unigram_set(str(ch.get("sanitized_content") or ch.get("content") or ""))
        if any(_token_jaccard(body_tokens, prev_toks) >= 0.68 for prev_toks in selected_token_sets):
            continue

        seen_article_keys.add(art_key)
        selected_token_sets.append(body_tokens)
        selected_specific.append(ch)
        if len(selected_specific) >= cap:
            break

    return selected_specific


def retrieve_hr_policy_chunks(
    conn: Any,
    query: str,
    *,
    embedding_provider: Optional[EmbeddingProvider] = None,
    top_k: Optional[int] = None,
    match_threshold: Optional[float] = None,
    document_id: Optional[str] = None,
    filter_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Phase C: Vector retrieval via existing public.match_hr_attendance_copilot_documents().

    Uses the exact same Gemini embedding model & output_dimensionality=768 as document embedding,
    applies match_threshold & dynamic relevance filtering, avoids returning irrelevant/duplicate chunks,
    recognizes broad overview queries vs specific clause queries, and preserves full metadata.
    """
    t0 = time.monotonic()
    bounded_k = max(1, min(int(top_k if top_k is not None else settings.hr_policy_match_count), 10))
    threshold = float(match_threshold if match_threshold is not None else settings.hr_policy_match_threshold)
    threshold = max(0.0, min(threshold, 0.99))

    overview_info = detect_policy_overview_scope(query) if not document_id else None
    is_overview = overview_info is not None
    overview_scope = overview_info["scope"] if overview_info else None

    eff_filter: Dict[str, Any] = dict(filter_metadata or {})
    resolved_doc_id = (
        document_id
        or infer_hr_policy_document_id(query)
        or (overview_info.get("document_id") if overview_info else None)
        or ""
    ).strip().upper()
    if resolved_doc_id:
        eff_filter["document_id"] = resolved_doc_id

    provider = embedding_provider if embedding_provider is not None else get_hr_policy_gemini_embedding_provider(
        output_dimensionality=HR_POLICY_REQUIRED_DIM
    )
    if provider is None:
        return {
            "status": "unconfigured",
            "sufficient_evidence": False,
            "reason": "Chưa cấu hình GEMINI_API_KEY / LLM_API_KEY để tạo vector truy vấn 768 chiều cho tài liệu nhân sự.",
            "retrieval_mode": "hr_policy_pgvector_unconfigured",
            "query_mode": "overview" if is_overview else "specific",
            "overview_scope": overview_scope,
            "suggested_followups": overview_info["suggested_followups"] if overview_info else [],
            "embedding_model": resolve_gemini_embedding_model(),
            "embedding_dim": HR_POLICY_REQUIRED_DIM,
            "match_threshold": threshold,
            "match_count": bounded_k,
            "filter_metadata": eff_filter,
            "chunks": [],
            "has_draft_sources": False,
            "has_proposed_values": False,
            "quarantined_injections": 0,
            "metrics": {"vector_ms": 0.0, "total_ms": round((time.monotonic() - t0) * 1000.0, 2), "candidate_count": 0},
        }

    query_vec = validate_embedding_vector(
        provider.embed_query(query),
        expected_dim=HR_POLICY_REQUIRED_DIM,
        model_name=provider.model_name,
    )

    pg = is_postgres_connection(conn)
    t_vec = time.monotonic()
    raw_matches: List[Dict[str, Any]] = []

    # For company-wide overview queries, fetch a wider candidate pool so all 4 policy pillars can be grouped cleanly
    sql_match_count = 15 if (is_overview and overview_scope == "all") else bounded_k
    sql_threshold = min(threshold, 0.55) if (is_overview and overview_scope == "all") else threshold

    if pg:
        filter_json = json.dumps(eff_filter, ensure_ascii=False)
        rows = conn.execute(
            f"""
            SELECT id, content, metadata, similarity
            FROM {HR_POLICY_MATCH_FUNCTION}(
                (?)::extensions.vector,
                ?,
                ?,
                (?)::jsonb
            )
            ORDER BY similarity DESC, id ASC
            """,
            (vector_to_pg_literal(query_vec), sql_threshold, sql_match_count, filter_json),
        ).fetchall()
        for r in rows:
            raw_matches.append(
                {
                    "id": int(r["id"]),
                    "content": str(r["content"] or ""),
                    "metadata": _parse_metadata(r["metadata"]),
                    "similarity": float(r["similarity"] or 0.0),
                }
            )
        retrieval_mode = "pgvector_match_hr_documents"
    else:
        # Isolated SQLite test store emulation matching exact SQL function semantics
        rows = conn.execute(
            f"""
            SELECT id, content, metadata, embedding
            FROM {HR_POLICY_TABLE_NAME}
            WHERE embedding IS NOT NULL
            """
        ).fetchall()
        scored: List[Dict[str, Any]] = []
        for r in rows:
            meta = _parse_metadata(r["metadata"])
            if eff_filter and not _metadata_matches_filter(meta, eff_filter):
                continue
            vec = json_to_vector(r["embedding"])
            if vec is None or vec.shape[0] != HR_POLICY_REQUIRED_DIM:
                continue
            sim = cosine_similarity(query_vec, vec)
            if sim >= sql_threshold:
                scored.append(
                    {
                        "id": int(r["id"]),
                        "content": str(r["content"] or ""),
                        "metadata": meta,
                        "similarity": float(sim),
                    }
                )
        scored.sort(key=lambda item: (-item["similarity"], item["id"]))
        raw_matches = scored[:sql_match_count]
        retrieval_mode = "sqlite_match_hr_documents_test"

    vector_ms = round((time.monotonic() - t_vec) * 1000.0, 2)

    normalized_candidates: List[Dict[str, Any]] = []
    quarantined = 0
    for item in raw_matches:
        ch = normalize_hr_policy_chunk(
            row_id=item["id"],
            content=item["content"],
            metadata_raw=item["metadata"],
            similarity=item["similarity"],
        )
        if ch is None:
            quarantined += 1
            continue
        if ch["similarity"] >= sql_threshold:
            normalized_candidates.append(ch)

    # Apply smart relevance filtering, boilerplate suppression, deduplication, and dynamic top-k capping
    final_chunks = filter_and_deduplicate_hr_chunks(
        normalized_candidates,
        query,
        is_overview=is_overview,
        overview_scope=overview_scope,
        threshold=sql_threshold,
        max_chunks=5 if (is_overview and overview_scope == "all") else (4 if is_overview else min(bounded_k, 3)),
        enable_borderline_lexical_check=pg,
    )

    total_ms = round((time.monotonic() - t0) * 1000.0, 2)
    sufficient = len(final_chunks) > 0
    has_draft = any(bool(ch.get("is_draft")) for ch in final_chunks)
    has_proposed = any(bool(ch.get("has_proposed_values")) for ch in final_chunks)

    return {
        "status": "success" if sufficient else "insufficient_data",
        "sufficient_evidence": sufficient,
        "reason": (
            ""
            if sufficient
            else (
                "Chưa tìm thấy quy định tương ứng trong bộ tài liệu nhân sự hiện có "
                "(không có điều khoản nào đạt ngưỡng liên quan yêu cầu; hệ thống không tự suy diễn ngoài tài liệu)."
            )
        ),
        "retrieval_mode": retrieval_mode,
        "mode": retrieval_mode,
        "query_mode": "overview" if is_overview else "specific",
        "overview_scope": overview_scope,
        "overview_label": overview_info["label"] if overview_info else None,
        "suggested_followups": overview_info["suggested_followups"] if (overview_info and sufficient) else [],
        "embedding_model": provider.model_name,
        "embedding_dim": HR_POLICY_REQUIRED_DIM,
        "offline_fallback": False,
        "match_threshold": threshold,
        "match_count": bounded_k,
        "filter_metadata": eff_filter,
        "chunks": final_chunks,
        "has_draft_sources": has_draft,
        "has_proposed_values": has_proposed,
        "quarantined_injections": quarantined,
        "metrics": {
            "bm25_ms": 0.0,
            "vector_ms": vector_ms,
            "total_ms": total_ms,
            "candidate_count": len(raw_matches),
            "filtered_count": len(final_chunks),
            "top_similarity": final_chunks[0]["similarity"] if final_chunks else 0.0,
        },
    }
