"""Live End-to-End Verification Suite for Supabase pgvector + Gemini Embedding (768-d) + Gemini 2.5 Flash.

IMPORTANT:
- This suite is SKIPPED by default during offline/unit test runs.
- Run ONLY AFTER:
  1. User has executed `UPLOAD_SUPABASE_HR.sql` in Supabase SQL Editor.
  2. `GEMINI_API_KEY` (or `LLM_API_KEY`) is set in `backend/.env`.
  3. Phase B embedding job (`python scripts/embed_hr_policy_documents.py`) has embedded all 60 chunks.
- Run command:
  RUN_LIVE_RAG_E2E=1 pytest tests/test_hr_policy_rag_e2e_live.py -v
"""

from __future__ import annotations

import os
import pytest

from app.core.security import AuthenticatedUser
from app.db.connection import get_connection, is_postgres_connection
from app.schemas.common import RoleEnum
from app.services.ai_orchestrator import answer_question_hybrid
from app.services.hr_policy_rag_service import inspect_hr_policy_store, retrieve_hr_policy_chunks
from app.services.rag_embeddings import resolve_gemini_api_key

LIVE_E2E_ENABLED = os.getenv("RUN_LIVE_RAG_E2E", "").strip() == "1"

pytestmark = pytest.mark.skipif(
    not LIVE_E2E_ENABLED,
    reason="Live Supabase + Gemini E2E tests require RUN_LIVE_RAG_E2E=1 after DB init & GEMINI_API_KEY setup.",
)


@pytest.fixture()
def live_pg_conn():
    if not resolve_gemini_api_key():
        pytest.skip("GEMINI_API_KEY / LLM_API_KEY chưa được cấu hình.")
    conn = get_connection()
    if not is_postgres_connection(conn):
        conn.close()
        pytest.skip("DATABASE_URL hiện không trỏ tới Supabase PostgreSQL.")
    try:
        yield conn
    finally:
        conn.close()


def _live_hr_user(conn) -> AuthenticatedUser:
    row = conn.execute(
        """
        SELECT u.user_id, u.username, e.employee_id, e.full_name, e.department_id,
               d.name AS department_name, e.position, e.start_date,
               e.annual_leave_balance, e.employment_status
        FROM users u
        JOIN employees e ON e.employee_id = u.employee_id
        JOIN departments d ON d.department_id = e.department_id
        WHERE LOWER(u.username) = 'hr@company.vn'
        LIMIT 1
        """
    ).fetchone()
    assert row is not None, "Expected hr@company.vn user in live Supabase DB"
    return AuthenticatedUser(
        user_id=str(row["user_id"]),
        username=str(row["username"]),
        role=RoleEnum.hr,
        employee_id=str(row["employee_id"]),
        full_name=str(row["full_name"]),
        department_id=str(row["department_id"]),
        department_name=str(row["department_name"]),
        position=str(row["position"]),
        start_date=str(row["start_date"]),
        annual_leave_balance=float(row["annual_leave_balance"]),
        employment_status=str(row["employment_status"]),
        permissions=["ai.ask.all", "ai.ask.self", "ai.ask.department"],
    )


def _cleanup_test_conv(conn, conv_id: str | None) -> None:
    if not conv_id:
        return
    try:
        conn.execute("DELETE FROM ai_messages WHERE conversation_id = ?", (conv_id,))
        conn.execute("DELETE FROM ai_conversations WHERE conversation_id = ?", (conv_id,))
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass


def test_live_supabase_table_60_chunks_768_dim_and_match_function(live_pg_conn):
    report = inspect_hr_policy_store(live_pg_conn)
    assert report["pgvector_installed"] is True
    assert report["table_exists"] is True
    assert report["embedding_dim_detected"] == 768
    assert report["match_function_exists"] is True
    assert report["total_chunks"] == 60
    assert report["embedded_chunks"] == 60
    assert report["missing_embedding_chunks"] == 0


def test_live_pgvector_retrieval_and_gemini_cited_policy_answer(live_pg_conn):
    ret = retrieve_hr_policy_chunks(live_pg_conn, "Quy định về làm thêm giờ tối đa bao nhiêu giờ?", top_k=5)
    assert ret["status"] == "success"
    assert ret["retrieval_mode"] == "pgvector_match_hr_documents"
    assert ret["embedding_dim"] == 768
    assert len(ret["chunks"]) >= 1

    res = answer_question_hybrid(
        live_pg_conn,
        _live_hr_user(live_pg_conn),
        "Quy định làm thêm giờ và giới hạn số giờ làm thêm tối đa như thế nào?",
    )
    try:
        assert res["status"] == "success"
        assert res["route"]["type"] == "RAG_ONLY"
        assert res["llm"]["used_llm"] is True
        assert res["verification"]["verified"] is True
        assert len(res["citations"]["rag"]) >= 1
        assert "DỰ THẢO" in res["answer"]
    finally:
        _cleanup_test_conv(live_pg_conn, res.get("conversation_id"))


def test_live_hybrid_sunday_rag_plus_sql(live_pg_conn):
    res = answer_question_hybrid(
        live_pg_conn,
        _live_hr_user(live_pg_conn),
        "Nhân viên đi làm Chủ Nhật được tính công như thế nào và hôm Chủ Nhật vừa rồi có bao nhiêu nhân viên đi làm?",
    )
    try:
        assert res["route"]["type"] == "HYBRID"
        assert len(res["citations"]["sql"]) >= 1
        assert len(res["citations"]["rag"]) >= 1
        assert "DỰ THẢO" in res["answer"]
    finally:
        _cleanup_test_conv(live_pg_conn, res.get("conversation_id"))


def test_live_out_of_document_query_admits_missing_policy(live_pg_conn):
    res = answer_question_hybrid(
        live_pg_conn,
        _live_hr_user(live_pg_conn),
        "Chính sách cấp cổ phiếu ESOP và tài trợ mua nhà ở nước ngoài quy định thế nào?",
    )
    try:
        assert res["route"]["type"] == "RAG_ONLY"
        assert res["status"] == "insufficient_data"
        assert res["citations"]["rag"] == []
    finally:
        _cleanup_test_conv(live_pg_conn, res.get("conversation_id"))
