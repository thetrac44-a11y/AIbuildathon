from __future__ import annotations

from typing import Any, Dict, List, Optional


def build_rag_citations(
    chunks: List[Dict[str, Any]],
    retrieval_mode: str = "hybrid",
    max_excerpt_chars: int = 320,
) -> List[Dict[str, Any]]:
    """Build strictly grounded RAG citations ONLY from verified, sanitized retrieved chunks."""
    citations: List[Dict[str, Any]] = []
    for idx, ch in enumerate(chunks, start=1):
        raw_excerpt = str(ch.get("sanitized_content") or ch.get("content") or "").strip()
        if not raw_excerpt:
            continue
        excerpt = (
            raw_excerpt[:max_excerpt_chars].rstrip() + "..."
            if len(raw_excerpt) > max_excerpt_chars
            else raw_excerpt
        )
        doc_title = str(ch.get("document_title") or ch.get("title") or "Tài liệu nội bộ")
        doc_code = ch.get("document_code") or None
        doc_status = ch.get("document_status") or None
        is_draft = bool(ch.get("is_draft")) or (str(doc_status or "").strip().upper() == "DỰ THẢO")
        has_proposed = bool(ch.get("has_proposed_values")) or ("[*]" in raw_excerpt)
        similarity = ch.get("similarity")
        citations.append(
            {
                "type": "rag",
                "citation_id": f"DOC-{idx}",
                "document_id": int(ch["document_id"]),
                "document_code": doc_code,
                "document_title": doc_title,
                "title": doc_title,
                "original_file_name": str(ch.get("original_file_name") or ch.get("source_file") or ""),
                "document_type": str(ch.get("document_type") or "policy"),
                "document_version": str(ch.get("document_version") or ch.get("version_label") or "1.0"),
                "version_label": str(ch.get("version_label") or "v1.0"),
                "document_status": doc_status,
                "is_draft": is_draft,
                "has_proposed_values": has_proposed,
                "effective_from": ch.get("effective_from"),
                "effective_to": ch.get("effective_to"),
                "article": ch.get("article") or ch.get("article_ref"),
                "rule_code": ch.get("rule_code"),
                "chapter": ch.get("chapter"),
                "section_title": str(ch.get("section_title") or ch.get("title") or ""),
                "article_ref": ch.get("article_ref") or ch.get("article"),
                "page_number": ch.get("page_number"),
                "chunk_id": int(ch["chunk_id"]),
                "chunk_code": ch.get("chunk_code"),
                "chunk_index": int(ch.get("chunk_index", 0)),
                "excerpt": excerpt,
                "retrieval_mode": retrieval_mode,
                "source_store": str(ch.get("source_store") or "document_chunks"),
                "similarity": round(float(similarity), 4) if similarity is not None else None,
                "scores": {
                    "bm25": round(float(ch.get("bm25_score") or 0.0), 4),
                    "vector": round(float(ch.get("vector_score") or (similarity or 0.0)), 4),
                    "hybrid": round(float(ch.get("hybrid_score") or (similarity or 0.0)), 4),
                },
            }
        )
    return citations


def build_sql_citation(
    source_label: str,
    scope_label: str,
    tool_name: str,
    record_count: int,
    period: Optional[str] = None,
    verified: bool = True,
) -> Dict[str, Any]:
    """Build business-friendly SQL evidence citation (shared with Phase 3 Hybrid Orchestrator)."""
    return {
        "type": "sql",
        "source_label": source_label,
        "scope_label": scope_label,
        "period": period,
        "record_count": int(record_count),
        "tool_name": tool_name,
        "verified": bool(verified),
    }


def format_rag_citations_markdown(citations: List[Dict[str, Any]]) -> str:
    """Format verified RAG citations into structured Vietnamese references with document code, article, version, and status."""
    if not citations:
        return ""
    lines: List[str] = ["**Nguồn tham khảo:**"]
    for c in citations:
        title = c.get("document_title") or c.get("title") or "Tài liệu nội bộ"
        doc_code = c.get("document_code")
        article = c.get("article") or c.get("article_ref")
        section = c.get("section_title")
        rule_code = c.get("rule_code")
        ver = c.get("version_label") or "v1.0"
        doc_status = c.get("document_status")

        parts: List[str] = []
        if article and doc_code:
            parts.append(f"Theo **{article}** – **{title}** (`{doc_code}`)")
        elif doc_code:
            parts.append(f"**{title}** (`{doc_code}`)")
        else:
            parts.append(f"**{title}**")

        if section and section != title and (not article or section.lower() != str(article).lower()):
            parts.append(section)
        if rule_code and rule_code.lower() not in " ".join(parts).lower():
            parts.append(f"Quy tắc {rule_code}")
        parts.append(f"Phiên bản {ver}")
        if doc_status:
            parts.append(f"Trạng thái: **{doc_status}**")
        if c.get("has_proposed_values"):
            parts.append("Có giá trị đề xuất `[*]`")
        if c.get("page_number"):
            parts.append(f"Trang {c['page_number']}")

        lines.append(f"- [{c['citation_id']}] " + " · ".join(parts))
    return "\n".join(lines)
