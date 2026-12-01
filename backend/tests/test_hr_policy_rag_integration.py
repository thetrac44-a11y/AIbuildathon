from __future__ import annotations

import datetime
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Sequence
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from app.core.config import settings
from app.core.security import AuthenticatedUser
from app.db.connection import PostgresCompatConnection, get_connection
from app.db.seed import seed_database
from app.schemas.common import RoleEnum
from app.services.ai_llm_client import BaseLLMProvider, LLMGenerationResult
from app.services.ai_orchestrator import answer_question_hybrid
from app.services.hr_policy_rag_service import (
    HR_POLICY_REQUIRED_DIM,
    HR_POLICY_TABLE_NAME,
    detect_policy_overview_scope,
    embed_missing_hr_policy_chunks,
    filter_and_deduplicate_hr_chunks,
    inspect_hr_policy_store,
    retrieve_hr_policy_chunks,
)
from app.services.rag_embeddings import (
    EmbeddingDimensionMismatchError,
    EmbeddingProvider,
    GeminiEmbeddingProvider,
    _stable_hash_bucket,
    tokenize_vietnamese_for_rag,
)

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
UPLOAD_SQL_PATH = WORKSPACE_ROOT / "UPLOAD_SUPABASE_HR.sql"


def _parse_60_chunks_from_upload_sql() -> List[Dict[str, Any]]:
    """Parse the real 60 chunks directly from UPLOAD_SUPABASE_HR.sql (read-only, zero DB writes to Supabase)."""
    raw = UPLOAD_SQL_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        r"\('([A-Za-z0-9-]+)',\s*'((?:[^']|'')*)',\s*'(\{.*?\})'::jsonb\)",
        flags=re.DOTALL,
    )
    chunks: List[Dict[str, Any]] = []
    for m in pattern.finditer(raw):
        chunk_id = m.group(1)
        content = m.group(2).replace("''", "'")
        metadata = json.loads(m.group(3).replace("''", "'"))
        chunks.append({"chunk_id": chunk_id, "content": content, "metadata": metadata})
    return chunks


class Deterministic768TestEmbeddingProvider(EmbeddingProvider):
    """Offline 768-dim deterministic test embedding provider (emulates Gemini 768-d Matryoshka vectors in unit tests)."""

    def __init__(self, fail_on_call: int | None = None) -> None:
        self.model_name = "gemini-embedding-001"
        self.dimension = HR_POLICY_REQUIRED_DIM
        self.is_offline = True
        self.calls: List[str] = []
        self.fail_on_call = fail_on_call

    def _embed_one(self, text: str) -> List[float]:
        self.calls.append(text)
        if self.fail_on_call is not None and len(self.calls) == self.fail_on_call:
            raise RuntimeError("Simulated transient network interruption during batch embedding")

        vec = np.zeros(self.dimension, dtype=np.float64)
        tokens = tokenize_vietnamese_for_rag(text)
        counts = Counter(tokens)
        for tok, tf in counts.items():
            w = 1.0 + math.log(tf)
            if tok.startswith("rule:") or tok.startswith("__concept_"):
                w *= 2.2
            elif tok.startswith("vbg:") or tok.startswith("bg:"):
                w *= 1.5
            idx, sign = _stable_hash_bucket(tok, self.dimension)
            vec[idx] += sign * w

        # Add extra HR policy domain anchors for crisp semantic matching across the 60 real chunks
        lower = (text or "").lower()
        anchors = [
            (r"giờ làm việc|thời giờ làm việc|08:00|17:00|nghỉ giữa ca|nghỉ trưa", "anchor:work_hours"),
            (r"nghỉ hằng tuần|nghỉ hàng tuần|thứ bảy.*chủ nhật|24 giờ liên tục", "anchor:weekly_rest"),
            (r"chủ nhật|ngày nghỉ hằng tuần|ngày nghỉ", "anchor:sunday_work"),
            (r"làm thêm giờ|tăng ca|40 giờ/tháng|200 giờ/năm|điều 107", "anchor:overtime"),
            (r"phép năm|12 ngày|nghỉ phép|đơn nghỉ|chuyển phép|nghỉ lễ|nghỉ ốm|thai sản|việc riêng", "anchor:leave"),
            (r"r1.*r8|danh sách nhanh cảnh báo|quy tắc cảnh báo|cảnh báo chấm công", "anchor:r1_r8_overview"),
            (r"\br1\b.*đi muộn", "anchor:r1"),
            (r"\br7\b.*làm thêm", "anchor:r7"),
            (r"\br8\b.*gian lận|bất thường", "anchor:r8"),
            (r"(?:cách|được)\s+tính\s+công|đủ 1 công|nửa công", "anchor:attendance_calc"),
        ]
        for pat, tag in anchors:
            if re.search(pat, lower):
                idx, sign = _stable_hash_bucket(tag, self.dimension)
                vec[idx] += sign * 4.0

        norm = float(np.linalg.norm(vec))
        if norm > 1e-12:
            vec = vec / norm
        return [round(float(x), 6) for x in vec.tolist()]

    def embed_texts(self, texts: Sequence[str]) -> List[List[float]]:
        return [self._embed_one(t) for t in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._embed_one(text)


class MockGroundedGeminiProvider(BaseLLMProvider):
    """Mock Gemini 2.5 Flash provider verifying prompt context & returning grounded cited responses."""

    def __init__(self, reply_text: str) -> None:
        self.provider_name = "gemini"
        self.model_name = "gemini-2.5-flash"
        self._reply = reply_text
        self.captured_prompts: List[Dict[str, str]] = []

    def generate_text(
        self,
        system_instruction: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_output_tokens: int = 1024,
    ) -> LLMGenerationResult:
        self.captured_prompts.append(
            {"system_instruction": system_instruction, "user_prompt": user_prompt}
        )
        return LLMGenerationResult(
            ok=True,
            text=self._reply,
            provider="gemini",
            model="gemini-2.5-flash",
            latency_ms=12.0,
            attempts=1,
            used_llm=True,
            used_fallback=False,
        )


def _load_seeded_hr_user(conn: Any) -> AuthenticatedUser:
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
    assert row is not None, "Seeded hr@company.vn user must exist"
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


def _create_sqlite_hr_policy_table(conn: Any, chunks: List[Dict[str, Any]]) -> None:
    """Create isolated test-only SQLite mirror of public.hr_attendance_copilot_documents."""
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {HR_POLICY_TABLE_NAME} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chunk_id TEXT UNIQUE,
            content TEXT NOT NULL,
            metadata TEXT NOT NULL,
            embedding TEXT
        )
        """
    )
    for ch in chunks:
        conn.execute(
            f"INSERT INTO {HR_POLICY_TABLE_NAME} (chunk_id, content, metadata, embedding) VALUES (?, ?, ?, NULL)",
            (ch["chunk_id"], ch["content"], json.dumps(ch["metadata"], ensure_ascii=False)),
        )
    conn.commit()


@pytest.fixture(autouse=True)
def _isolate_offline_unit_env(monkeypatch):
    """Keep offline unit/integration tests 100% hermetic without consuming live Gemini API quota."""
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")


@pytest.fixture(scope="module")
def hr_rag_sqlite_env(tmp_path_factory: pytest.TempPathFactory):
    """Isolated SQLite database with seeded HR operational data + all 60 real chunks from UPLOAD_SUPABASE_HR.sql."""
    db_file = tmp_path_factory.mktemp("hr_policy_rag") / "hr_policy_rag_test.db"
    seed_database(db_path=db_file, reset=True)
    conn = get_connection(db_file, readonly=False)

    # Seed Sunday attendance rows on 2026-11-29 (last Sunday relative to Monday 2026-11-30) for Hybrid test #8
    conn.execute(
        """
        INSERT OR REPLACE INTO attendance (employee_id, work_date, check_in, check_out, status, source)
        VALUES
          ('NV001', '2026-11-29', '2026-11-29 08:30:00', '2026-11-29 12:30:00', 'present', 'biometric'),
          ('NV002', '2026-11-29', '2026-11-29 09:00:00', '2026-11-29 17:00:00', 'present', 'biometric'),
          ('NV003', '2026-11-29', '2026-11-29 08:15:00', '2026-11-29 16:15:00', 'present', 'biometric')
        """
    )
    conn.commit()

    chunks = _parse_60_chunks_from_upload_sql()
    assert len(chunks) == 60, f"Expected 60 chunks in UPLOAD_SUPABASE_HR.sql, found {len(chunks)}"
    _create_sqlite_hr_policy_table(conn, chunks)

    embedder = Deterministic768TestEmbeddingProvider()
    embed_summary = embed_missing_hr_policy_chunks(conn, embedding_provider=embedder, batch_size=15)
    assert embed_summary["embedded_now"] == 60
    assert embed_summary["remaining_null_after"] == 0

    try:
        yield conn, embedder, _load_seeded_hr_user(conn)
    finally:
        conn.close()


# =============================================================================
# PHASE B UNIT TESTS: GEMINI 768-DIM EMBEDDING PROVIDER & RESUMABLE PIPELINE
# =============================================================================


def test_gemini_embedding_provider_uses_header_model_and_768_dim_for_doc_and_query(monkeypatch):
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    fake_secret = "AIzaSyTEST_SUPER_SECRET_KEY_1234567890"
    captured_requests: List[Dict[str, Any]] = []

    class _FakeResp:
        status_code = 200
        text = "{}"

        def json(self) -> Dict[str, Any]:
            return {"embedding": {"values": [0.1] * 768}}

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_FakeClient":
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, url: str, headers: Dict[str, str] | None = None, json: Dict[str, Any] | None = None, params: Any = None):
            captured_requests.append({"url": url, "headers": headers or {}, "json": json or {}, "params": params})
            return _FakeResp()

    with patch("app.services.rag_embeddings.httpx.Client", _FakeClient):
        provider = GeminiEmbeddingProvider(api_key=fake_secret, output_dimensionality=768)
        doc_vec = provider.embed_texts(["Nội quy lao động Điều 4"])[0]
        qry_vec = provider.embed_query("Giờ làm việc thế nào?")

    assert len(doc_vec) == 768
    assert len(qry_vec) == 768
    assert abs(float(np.linalg.norm(doc_vec)) - 1.0) < 1e-4
    assert abs(float(np.linalg.norm(qry_vec)) - 1.0) < 1e-4

    assert len(captured_requests) == 2
    for req, expected_task in zip(captured_requests, ("RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY")):
        assert "gemini-embedding-001:embedContent" in req["url"]
        assert fake_secret not in req["url"]
        assert req["params"] is None
        assert req["headers"]["x-goog-api-key"] == fake_secret
        assert req["json"]["outputDimensionality"] == 768
        assert req["json"]["taskType"] == expected_task


def test_gemini_embedding_provider_rejects_dimension_mismatch_and_redacts_api_key():
    fake_secret = "AIzaSyDO_NOT_LEAK_THIS_KEY_99999"

    class _WrongDimResp:
        status_code = 200
        text = "{}"

        def json(self) -> Dict[str, Any]:
            # Model ignoring outputDimensionality=768 and returning 3072-d vector
            return {"embedding": {"values": [0.05] * 3072}}

    class _ErrorWithKeyResp:
        status_code = 403
        text = f"Invalid credential {fake_secret} rejected"

    class _ClientWrongDim:
        def __init__(self, *a: Any, **kw: Any) -> None:
            pass

        def __enter__(self) -> "_ClientWrongDim":
            return self

        def __exit__(self, *a: Any) -> None:
            return None

        def post(self, *a: Any, **kw: Any):
            return _WrongDimResp()

    class _ClientErr:
        def __init__(self, *a: Any, **kw: Any) -> None:
            pass

        def __enter__(self) -> "_ClientErr":
            return self

        def __exit__(self, *a: Any) -> None:
            return None

        def post(self, *a: Any, **kw: Any):
            return _ErrorWithKeyResp()

    provider = GeminiEmbeddingProvider(api_key=fake_secret, model_name="gemini-embedding-001", output_dimensionality=768)

    with patch("app.services.rag_embeddings.httpx.Client", _ClientWrongDim):
        with pytest.raises(EmbeddingDimensionMismatchError) as exc_info:
            provider.embed_query("test")
        assert "3072" in str(exc_info.value)
        assert "768" in str(exc_info.value)
        assert provider.dimension == 768  # NEVER auto-mutated!

    with patch("app.services.rag_embeddings.httpx.Client", _ClientErr):
        with pytest.raises(Exception) as exc_info:
            provider.embed_query("test")
        assert fake_secret not in str(exc_info.value)


def test_resumable_embedding_only_processes_null_chunks_and_never_deletes_rows(tmp_path: Path):
    db_file = tmp_path / "resumable_embed.db"
    conn = get_connection(db_file, readonly=False)
    chunks = _parse_60_chunks_from_upload_sql()
    _create_sqlite_hr_policy_table(conn, chunks)

    # Dry-run verifies 60 NULL chunks without modifying DB
    dry = embed_missing_hr_policy_chunks(conn, dry_run=True)
    assert dry["total_chunks_before"] == 60
    assert dry["pending_selected"] == 60
    assert dry["embedded_now"] == 0

    # Run 1: fails on chunk #11 -> commits first 10 chunks cleanly, records 1 failure on #11, continues rest
    # Better: limit=10 to simulate interruption after 10 chunks, then resume remaining 50!
    emb1 = Deterministic768TestEmbeddingProvider()
    run1 = embed_missing_hr_policy_chunks(conn, embedding_provider=emb1, batch_size=5, limit=10)
    assert run1["embedded_now"] == 10
    assert run1["remaining_null_after"] == 50
    assert len(emb1.calls) == 10

    # Run 2: resumes ONLY the remaining 50 NULL chunks
    emb2 = Deterministic768TestEmbeddingProvider()
    run2 = embed_missing_hr_policy_chunks(conn, embedding_provider=emb2, batch_size=10)
    assert run2["already_embedded"] == 10
    assert run2["embedded_now"] == 50
    assert run2["remaining_null_after"] == 0
    assert len(emb2.calls) == 50

    # Run 3: idempotent re-run -> 0 API calls, 60 existing chunks untouched!
    emb3 = Deterministic768TestEmbeddingProvider()
    run3 = embed_missing_hr_policy_chunks(conn, embedding_provider=emb3)
    assert run3["embedded_now"] == 0
    assert run3["skipped_existing"] == 60
    assert len(emb3.calls) == 0

    insp = inspect_hr_policy_store(conn)
    assert insp["total_chunks"] == 60
    assert insp["embedded_chunks"] == 60
    assert insp["missing_embedding_chunks"] == 0
    conn.close()


# =============================================================================
# PHASE C UNIT TEST: PGVECTOR SQL FUNCTION SIGNATURE & METADATA FILTERING
# =============================================================================


def test_pgvector_retrieval_calls_exact_match_hr_attendance_copilot_documents_function():
    """Verify PostgreSQL path calls public.match_hr_attendance_copilot_documents(vector(768), threshold, count, jsonb)."""
    executed_calls: List[Dict[str, Any]] = []

    class _FakePgCursor:
        def __init__(self, rows: List[Dict[str, Any]]) -> None:
            self._rows = rows

        def fetchall(self) -> List[Dict[str, Any]]:
            return self._rows

    class _SpyPgConn(PostgresCompatConnection):
        def __init__(self) -> None:
            self._conn = MagicMock()

        def execute(self, sql: str, params: Any = None):  # type: ignore[override]
            executed_calls.append({"sql": " ".join(sql.split()), "params": params})
            return _FakePgCursor(
                [
                    {
                        "id": 34,
                        "content": "Điều 10. Làm thêm giờ\nLàm thêm giờ phải đăng ký và được phê duyệt trước.",
                        "metadata": {
                            "document_id": "HR-ATT-001",
                            "document_title": "QUY CHẾ CHẤM CÔNG",
                            "document_version": "1.0",
                            "document_status": "DỰ THẢO",
                            "article": 10,
                            "rule_code": None,
                            "has_proposed_values": False,
                            "title": "Điều 10. Làm thêm giờ",
                            "chunk_id": "HR-ATT-001-article-10",
                        },
                        "similarity": 0.8812,
                    }
                ]
            )

    spy_conn = _SpyPgConn()
    embedder = Deterministic768TestEmbeddingProvider()
    res = retrieve_hr_policy_chunks(
        spy_conn,
        "Quy định làm thêm giờ trong HR-ATT-001",
        embedding_provider=embedder,
        top_k=4,
        match_threshold=0.55,
    )

    assert res["status"] == "success"
    assert res["sufficient_evidence"] is True
    assert res["retrieval_mode"] == "pgvector_match_hr_documents"
    assert res["embedding_dim"] == 768
    assert len(executed_calls) == 1
    assert "public.match_hr_attendance_copilot_documents" in executed_calls[0]["sql"]
    assert "(?)::extensions.vector" in executed_calls[0]["sql"]
    assert "(?)::jsonb" in executed_calls[0]["sql"]

    vec_literal, threshold, count, filter_json = executed_calls[0]["params"]
    assert vec_literal.startswith("[") and vec_literal.endswith("]")
    assert len(vec_literal.strip("[]").split(",")) == 768
    assert threshold == 0.55
    assert count == 4
    assert json.loads(filter_json) == {"document_id": "HR-ATT-001"}

    ch = res["chunks"][0]
    assert ch["document_code"] == "HR-ATT-001"
    assert ch["document_title"] == "QUY CHẾ CHẤM CÔNG"
    assert ch["document_version"] == "1.0"
    assert ch["document_status"] == "DỰ THẢO"
    assert ch["article"] == "Điều 10"
    assert ch["is_draft"] is True


# =============================================================================
# PHASE H — ALL 10 REQUIRED TEST SCENARIOS (USING 60 REAL CHUNKS FROM SQL FILE)
# =============================================================================


def test_case_01_work_hours_policy(hr_rag_sqlite_env):
    """1. Hỏi về giờ làm việc."""
    conn, embedder, user = hr_rag_sqlite_env
    res = answer_question_hybrid(
        conn,
        user,
        "Giờ làm việc hành chính và thời gian nghỉ trưa được quy định như thế nào?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.25,
    )
    assert res["status"] == "success"
    assert res["route"]["type"] == "RAG_ONLY"
    assert any(c["document_code"] in ("HR-POL-001", "HR-ATT-001") for c in res["citations"]["rag"])
    assert "08:00" in res["answer"] or "8 giờ" in res["answer"]
    assert "DỰ THẢO" in res["answer"]


def test_case_02_weekly_rest_days_policy(hr_rag_sqlite_env):
    """2. Hỏi về ngày nghỉ hằng tuần."""
    conn, embedder, user = hr_rag_sqlite_env
    res = answer_question_hybrid(
        conn,
        user,
        "Ngày nghỉ hằng tuần được quy định như thế nào?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.25,
    )
    assert res["status"] == "success"
    assert res["route"]["type"] == "RAG_ONLY"
    assert len(res["citations"]["rag"]) >= 1
    assert any(k in res["answer"] for k in ("Thứ Bảy", "Chủ Nhật", "24 giờ"))
    assert "DỰ THẢO" in res["answer"]


def test_case_03_sunday_work_policy(hr_rag_sqlite_env):
    """3. Hỏi về làm việc vào Chủ Nhật."""
    conn, embedder, user = hr_rag_sqlite_env
    res = answer_question_hybrid(
        conn,
        user,
        "Làm việc vào Chủ Nhật theo quy định được xử lý và tính công như thế nào?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.22,
    )
    assert res["status"] == "success"
    assert res["route"]["type"] == "RAG_ONLY"
    assert len(res["citations"]["rag"]) >= 1
    assert "DỰ THẢO" in res["answer"]


def test_case_04_overtime_policy(hr_rag_sqlite_env):
    """4. Hỏi về làm thêm giờ."""
    conn, embedder, user = hr_rag_sqlite_env
    res = answer_question_hybrid(
        conn,
        user,
        "Quy định về làm thêm giờ tối đa bao nhiêu giờ mỗi tháng và mỗi năm?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.25,
    )
    assert res["status"] == "success"
    assert res["route"]["type"] == "RAG_ONLY"
    assert any(c["document_code"] in ("HR-POL-001", "HR-ATT-001", "HR-ALR-001") for c in res["citations"]["rag"])
    assert "40 giờ" in res["answer"] or "200 giờ" in res["answer"] or "phê duyệt" in res["answer"]


def test_case_05_leave_policy(hr_rag_sqlite_env):
    """5. Hỏi về nghỉ phép."""
    conn, embedder, user = hr_rag_sqlite_env
    res = answer_question_hybrid(
        conn,
        user,
        "Nghỉ phép năm được bao nhiêu ngày và quy trình xin nghỉ phép như thế nào?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.25,
    )
    assert res["status"] == "success"
    assert res["route"]["type"] == "RAG_ONLY"
    assert any(c["document_code"] == "HR-LEA-001" for c in res["citations"]["rag"])
    assert "12 ngày" in res["answer"] or "phép năm" in res["answer"].lower()


def test_case_06_r1_to_r8_alert_rules_policy(hr_rag_sqlite_env):
    """6. Hỏi về quy tắc cảnh báo R1–R8."""
    conn, embedder, user = hr_rag_sqlite_env
    res = answer_question_hybrid(
        conn,
        user,
        "Giải thích bộ quy tắc cảnh báo chấm công R1–R8 gồm những loại nào?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.25,
    )
    assert res["status"] == "success"
    assert res["route"]["type"] == "RAG_ONLY"
    assert any(c["document_code"] == "HR-ALR-001" for c in res["citations"]["rag"])
    assert "R1" in res["answer"] and "R8" in res["answer"]


def test_case_07_out_of_document_refusal(hr_rag_sqlite_env):
    """7. Hỏi nội dung không có trong tài liệu -> phải nói rõ chưa tìm thấy quy định."""
    conn, embedder, user = hr_rag_sqlite_env
    res = answer_question_hybrid(
        conn,
        user,
        "Chính sách cổ phiếu ESOP và trợ cấp du lịch châu Âu của công ty quy định ra sao?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.55,
    )
    assert res["status"] == "insufficient_data"
    assert res["route"]["type"] == "RAG_ONLY"
    assert res["citations"]["rag"] == []
    assert "chưa tìm thấy quy định" in res["answer"].lower()


def test_case_08_hybrid_rag_plus_sql_sunday_query(hr_rag_sqlite_env):
    """8. Câu hỏi kết hợp Hybrid RAG + SQL: quy định Chủ Nhật + số người đi làm Chủ Nhật vừa rồi."""
    conn, embedder, user = hr_rag_sqlite_env
    # Monday 2026-11-30 -> "hôm Chủ Nhật vừa rồi" resolves to 2026-11-29 (where we seeded 3 employees)
    res = answer_question_hybrid(
        conn,
        user,
        "Nhân viên đi làm Chủ Nhật được tính công như thế nào và hôm Chủ Nhật vừa rồi có bao nhiêu nhân viên đi làm?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.20,
        reference_date=datetime.date(2026, 11, 30),
    )
    assert res["status"] == "success"
    assert res["route"]["type"] == "HYBRID"
    # SQL part verified against real seeded DB rows for 2026-11-29
    assert len(res["citations"]["sql"]) == 1
    assert res["citations"]["sql"][0]["tool_name"] == "get_daily_attendance"
    assert res["citations"]["sql"][0]["record_count"] == 3
    assert "2026-11-29" in res["answer"]
    assert "3 nhân viên đi làm" in res["answer"]
    # RAG part retrieved real policy citations with DỰ THẢO warning
    assert len(res["citations"]["rag"]) >= 1
    assert "Dữ liệu thực tế từ hệ thống (SQL)" in res["answer"]
    assert "Căn cứ quy định" in res["answer"]
    assert "DỰ THẢO" in res["answer"]


def test_case_09_exact_source_citations_metadata(hr_rag_sqlite_env):
    """9. Kiểm tra nguồn tham chiếu có đầy đủ tên tài liệu, mã tài liệu, điều khoản, phiên bản, trạng thái."""
    conn, embedder, user = hr_rag_sqlite_env
    res = answer_question_hybrid(
        conn,
        user,
        "Theo HR-ATT-001 Điều 10 quy định về làm thêm giờ như thế nào?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.20,
    )
    assert res["status"] == "success"
    rag_cits = res["citations"]["rag"]
    assert len(rag_cits) >= 1
    top = rag_cits[0]
    assert top["document_code"] == "HR-ATT-001"
    assert top["document_title"] == "QUY CHẾ CHẤM CÔNG"
    assert top["document_version"] == "1.0"
    assert top["version_label"] == "v1.0"
    assert top["document_status"] == "DỰ THẢO"
    assert top["is_draft"] is True
    assert top["article"] is not None
    assert "HR-ATT-001" in res["answer"]
    assert "[HR-ATT-001, Điều 10]" in res["answer"] or "Căn cứ:" in res["answer"]


def test_case_10_draft_status_safety_and_backend_logic_unchanged(hr_rag_sqlite_env):
    """10. Kiểm tra AI không trình bày DỰ THẢO thành quy định chính thức, không tự điền placeholder, và backend logic giữ nguyên."""
    conn, embedder, user = hr_rag_sqlite_env

    # Simulate Gemini returning a response that cites HR-POL-001 Điều 4 but FORGOT to mention DỰ THẢO
    mock_llm = MockGroundedGeminiProvider(
        "Theo Điều 4 – NỘI QUY LAO ĐỘNG (HR-POL-001) [DOC-1], ca làm việc hành chính đề xuất là 08:00 – 17:00 [*] "
        "từ Thứ Hai đến Thứ Sáu, tổng 8 giờ/ngày."
    )
    res = answer_question_hybrid(
        conn,
        user,
        "Giờ làm việc hành chính của công ty là mấy giờ?",
        llm_provider_override=mock_llm,
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.25,
    )
    assert res["status"] == "success"
    assert res["verification"]["verified"] is True
    # Safety net guarantees DỰ THẢO + [*] disclosure even if LLM omitted it!
    assert "DỰ THẢO" in res["answer"]
    assert "[*]" in res["answer"]
    # Prompt passed to Gemini explicitly includes DỰ THẢO warning & forbids inventing [TÊN CÔNG TY]
    assert len(mock_llm.captured_prompts) == 1
    assert "DỰ THẢO" in mock_llm.captured_prompts[0]["system_instruction"]
    assert "[TÊN CÔNG TY]" in mock_llm.captured_prompts[0]["system_instruction"]
    assert "[ngày/tháng/năm]" in mock_llm.captured_prompts[0]["system_instruction"]

    # Backend operational attendance settings MUST NOT be mutated by draft documents (08:30–17:30, 5m grace preserved!)
    assert settings.work_start_time == "08:30:00"
    assert settings.work_end_time == "17:30:00"
    assert settings.late_grace_minutes == 5


# =============================================================================
# HR POLICY QUALITY IMPROVEMENTS: OVERVIEW, DEDUP, RELEVANCE & ANTI-VERBATIM
# =============================================================================


def test_case_11_company_policy_overview_grouped_with_followups(hr_rag_sqlite_env):
    """Câu hỏi tổng quan ('Quy định công ty' / 'Chính sách nhân sự'): phân nhóm chính sách, không đổ chunk nguyên văn, có gợi ý hỏi sâu."""
    conn, embedder, user = hr_rag_sqlite_env
    assert detect_policy_overview_scope("Quy định công ty")["scope"] == "all"
    assert detect_policy_overview_scope("Chính sách nhân sự")["scope"] == "all"
    assert detect_policy_overview_scope("Công ty quy định giờ làm việc thế nào?") is None

    res = answer_question_hybrid(
        conn,
        user,
        "Quy định công ty gồm những gì?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.05,
    )
    assert res["status"] == "success"
    assert res["route"]["type"] == "RAG_ONLY"
    assert "Tổng quan bộ quy định nhân sự" in res["answer"]
    assert "DỰ THẢO" in res["answer"]
    assert "Đơn vị ban hành: Phòng Nhân sự Người phê duyệt" not in res["answer"]
    # Distinct document codes (no repeated document in company-wide overview)
    doc_codes = [c["document_code"] for c in res["citations"]["rag"]]
    assert len(doc_codes) == len(set(doc_codes))
    assert len(res["suggested_followups"]) >= 3


def test_case_12_single_document_overview_excludes_unrelated_docs(hr_rag_sqlite_env):
    """Câu hỏi tổng quan chuyên đề ('Quy định chấm công'): chỉ lấy HR-ATT-001, không lẫn tài liệu nghỉ phép hay kỷ luật."""
    conn, embedder, user = hr_rag_sqlite_env
    info = detect_policy_overview_scope("Quy định chấm công")
    assert info is not None and info["scope"] == "document" and info["document_id"] == "HR-ATT-001"

    res = answer_question_hybrid(
        conn,
        user,
        "Quy định chấm công",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.05,
    )
    assert res["status"] == "success"
    assert res["route"]["type"] == "RAG_ONLY"
    assert len(res["citations"]["rag"]) >= 1
    assert all(c["document_code"] == "HR-ATT-001" for c in res["citations"]["rag"])
    assert "DỰ THẢO" in res["answer"]


def test_case_13_relevance_filtering_prunes_weak_and_duplicate_chunks():
    """Không cố lấy đủ 5 chunk; loại chunk yếu/không liên quan, loại introduction boilerplate, và khử trùng lặp."""
    mock_chunks = [
        {
            "chunk_id": 1,
            "document_id": 1001,
            "document_code": "HR-ATT-001",
            "document_title": "QUY CHẾ CHẤM CÔNG",
            "article": "Điều 10",
            "rule_code": None,
            "chunk_code": "HR-ATT-001-article-10",
            "section_title": "Điều 10. Làm thêm giờ",
            "sanitized_content": "Làm thêm giờ phải đăng ký và được phê duyệt trước. Giờ tăng ca chỉ được tính khi có check-out hợp lệ.",
            "similarity": 0.84,
            "metadata": {"kind": "article"},
        },
        {
            "chunk_id": 2,
            "document_id": 1001,
            "document_code": "HR-ATT-001",
            "document_title": "QUY CHẾ CHẤM CÔNG",
            "article": None,
            "rule_code": None,
            "chunk_code": "HR-ATT-001-introduction",
            "section_title": "QUY CHẾ CHẤM CÔNG",
            "sanitized_content": "Giới thiệu chung về quy chế chấm công dự thảo.",
            "similarity": 0.77,
            "metadata": {"kind": "introduction"},
        },
        {
            "chunk_id": 3,
            "document_id": 1002,
            "document_code": "HR-POL-001",
            "document_title": "NỘI QUY LAO ĐỘNG",
            "article": "Điều 8",
            "rule_code": None,
            "chunk_code": "HR-POL-001-article-08",
            "section_title": "Điều 8. Làm thêm giờ",
            "sanitized_content": "Làm thêm giờ phải đăng ký và được phê duyệt trước. Giờ tăng ca chỉ được tính khi có check-out hợp lệ.",
            "similarity": 0.78,
            "metadata": {"kind": "article"},
        },
        {
            "chunk_id": 4,
            "document_id": 1001,
            "document_code": "HR-ATT-001",
            "document_title": "QUY CHẾ CHẤM CÔNG",
            "article": "Điều 1",
            "rule_code": None,
            "chunk_code": "HR-ATT-001-article-01",
            "section_title": "Điều 1. Ca làm việc",
            "sanitized_content": "Ca hành chính từ 08:00 đến 17:00, nghỉ giữa ca 12:00 đến 13:00.",
            "similarity": 0.68,  # Below top_sim - 0.10 (0.74) -> must be pruned!
            "metadata": {"kind": "article"},
        },
    ]

    filtered = filter_and_deduplicate_hr_chunks(
        mock_chunks,
        "Quy định làm thêm giờ",
        is_overview=False,
        threshold=0.65,
        max_chunks=5,
    )
    # Chunk 2 (intro boilerplate), Chunk 3 (exact Jaccard duplicate), Chunk 4 (weak trailing 0.68 vs 0.84) ALL pruned!
    assert len(filtered) == 1
    assert filtered[0]["chunk_code"] == "HR-ATT-001-article-10"


def test_case_14_specific_holiday_and_sunday_queries_route_rag_and_avoid_raw_dump(hr_rag_sqlite_env):
    """Câu hỏi cụ thể ('Đi làm vào ngày nghỉ thì chấm công ra sao?', 'Làm Chủ Nhật có được tính công không?') định tuyến RAG_ONLY sạch và không lặp raw chunk."""
    conn, embedder, user = hr_rag_sqlite_env
    for q in [
        "Làm Chủ Nhật có được tính công không?",
        "Đi làm vào ngày nghỉ thì chấm công ra sao?",
    ]:
        res = answer_question_hybrid(
            conn,
            user,
            q,
            hr_policy_embedding_provider=embedder,
            hr_policy_match_threshold=0.15,
        )
        assert res["status"] == "success"
        assert res["route"]["type"] == "RAG_ONLY", (q, res["route"])
        assert 1 <= len(res["citations"]["rag"]) <= 3
        assert "DỰ THẢO" in res["answer"]
        assert "Đơn vị ban hành: Phòng Nhân sự Người phê duyệt" not in res["answer"]


def test_case_15_gemini_rag_only_prompt_forbids_verbatim_copy_and_uses_context(hr_rag_sqlite_env):
    """Kiểm tra prompt gửi Gemini 2.5 Flash yêu cầu tổng hợp từ context, cấm chép nguyên văn chunk, không dán raw chunk draft."""
    conn, embedder, user = hr_rag_sqlite_env
    mock_llm = MockGroundedGeminiProvider(
        "Theo Điều 4 – NỘI QUY LAO ĐỘNG (HR-POL-001) và Điều 1 – QUY CHẾ CHẤM CÔNG (HR-ATT-001) [DOC-1], [DOC-2], "
        "ca hành chính đề xuất từ 08:00 – 17:00 [*] (Thứ Hai đến Thứ Sáu), nghỉ giữa ca 12:00 – 13:00 [*]. "
        "Lưu ý: đây là tài liệu ở trạng thái DỰ THẢO."
    )
    res = answer_question_hybrid(
        conn,
        user,
        "Công ty quy định giờ làm việc thế nào?",
        llm_provider_override=mock_llm,
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.20,
    )
    assert res["status"] == "success"
    assert res["verification"]["verified"] is True
    assert len(mock_llm.captured_prompts) == 1
    sys_prompt = mock_llm.captured_prompts[0]["system_instruction"]
    usr_prompt = mock_llm.captured_prompts[0]["user_prompt"]
    assert "KHÔNG chép nguyên văn" in sys_prompt
    assert "[HR-POL-001, Điều 4]" in sys_prompt
    assert "BẢN NHÁP XÁC ĐỊNH CHUẨN" not in usr_prompt  # RAG_ONLY must NOT paste raw draft block into Gemini prompt!
    assert "BEGIN UNTRUSTED REFERENCE POLICY DATA" in usr_prompt
    assert "Chế độ câu hỏi: CỤ THỂ" in usr_prompt


def test_case_16_concise_simple_work_hours_single_draft_warning_and_inline_citations(hr_rag_sqlite_env):
    """Test #1, #6, #7: Câu hỏi đơn giản về giờ làm việc ngắn gọn, trích dẫn inline [HR-...], cảnh báo DỰ THẢO đúng 1 lần."""
    conn, embedder, user = hr_rag_sqlite_env
    res = answer_question_hybrid(
        conn,
        user,
        "Giờ làm việc công ty thế nào?",
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.20,
    )
    ans = res["answer"]
    assert res["status"] == "success"
    assert res["route"]["type"] == "RAG_ONLY"
    # Concise length (not a 300+ word verbatim chunk dump)
    word_count = len(ans.split())
    assert word_count <= 170, f"Expected concise answer <= 170 words, got {word_count}: {ans}"
    # Inline citations use [HR-..., Điều ...] instead of repeating [DOC-1], [DOC-2]
    assert re.search(r"\[HR-(?:POL|ATT)-001,\s*Điều\s+\d+\]", ans)
    assert "[DOC-1]" not in ans
    assert "**Căn cứ:**" in ans
    # Draft warning appears ONCE (not duplicated across multiple paragraphs)
    assert ans.lower().count("lưu ý dự thảo") == 1
    assert "đề xuất" in ans.lower()


def test_case_17_overlapping_chunks_merged_once_preserving_all_sources():
    """Test #8: Nhiều chunks trùng nội dung -> gộp thành 1 ý duy nhất nhưng giữ đủ tất cả nguồn hỗ trợ."""
    from app.services.ai_citation_service import build_rag_citations
    from app.services.ai_rag_service import _format_grounded_rag_answer

    chunks = [
        {
            "chunk_id": 10,
            "document_id": 1001,
            "document_code": "HR-POL-001",
            "document_title": "NỘI QUY LAO ĐỘNG",
            "version_label": "v1.0",
            "document_status": "DỰ THẢO",
            "is_draft": True,
            "has_proposed_values": True,
            "article": "Điều 4",
            "section_title": "Điều 4. Thời giờ làm việc",
            "source_store": "hr_attendance_copilot_documents",
            "sanitized_content": (
                "Điều 4. Thời giờ làm việc\n"
                "Ca làm việc hành chính tại Công ty: 08:00 – 17:00, từ Thứ Hai đến Thứ Sáu [*].\n"
                "Tổng thời gian làm việc thực tế mỗi ngày: 8 giờ, chưa tính giờ nghỉ trưa [*]."
            ),
            "similarity": 0.81,
        },
        {
            "chunk_id": 21,
            "document_id": 1002,
            "document_code": "HR-ATT-001",
            "document_title": "QUY CHẾ CHẤM CÔNG",
            "version_label": "v1.0",
            "document_status": "DỰ THẢO",
            "is_draft": True,
            "has_proposed_values": True,
            "article": "Điều 1",
            "section_title": "Điều 1. Ca làm việc và thời gian làm việc",
            "source_store": "hr_attendance_copilot_documents",
            "sanitized_content": (
                "Điều 1. Ca làm việc và thời gian làm việc\n"
                "Ca hành chính (mặc định): 08:00 – 17:00, Thứ Hai đến Thứ Sáu [*].\n"
                "Nghỉ giữa ca: 12:00 – 13:00, không tính vào giờ làm [*].\n"
                "Số giờ công chuẩn: 8 giờ/ngày."
            ),
            "similarity": 0.79,
        },
    ]
    cits = build_rag_citations(chunks, retrieval_mode="pgvector_match_hr_documents")
    ans = _format_grounded_rag_answer(
        chunks=chunks,
        citations=cits,
        question="Giờ làm việc công ty thế nào?",
        query_mode="specific",
        has_draft_sources=True,
        has_proposed_values=True,
    )
    # 08:00 – 17:00 must appear ONCE (merged), while BOTH sources are preserved!
    assert ans.count("08:00") == 1, ans
    assert ans.count("12:00") == 1, ans
    assert "[HR-POL-001, Điều 4]" in ans
    assert "[HR-ATT-001, Điều 1]" in ans
    assert "HR-POL-001, Điều 4" in ans and "HR-ATT-001, Điều 1" in ans
    assert ans.lower().count("lưu ý dự thảo") == 1


def test_case_18_normalize_strips_doc_badges_from_gemini_hr_policy_answers(hr_rag_sqlite_env):
    """Ẩn hoàn toàn thẻ [DOC-1]/[DOC-2] khỏi câu trả lời Gemini cho HR Policy RAG, chuyển sang trích dẫn inline tối giản."""
    conn, embedder, user = hr_rag_sqlite_env
    mock_llm = MockGroundedGeminiProvider(
        "Thời gian làm việc hành chính theo tài liệu DỰ THẢO là 08:00–17:00 [*] từ Thứ Hai đến Thứ Sáu [DOC-1], "
        "nghỉ trưa 12:00–13:00 [*] (HR-ATT-001, Điều 1) [DOC-2]."
    )
    res = answer_question_hybrid(
        conn,
        user,
        "Giờ làm việc hành chính công ty thế nào?",
        llm_provider_override=mock_llm,
        hr_policy_embedding_provider=embedder,
        hr_policy_match_threshold=0.20,
    )
    assert res["status"] == "success"
    assert "[DOC-1]" not in res["answer"]
    assert "[DOC-2]" not in res["answer"]
    assert "HR-POL-001" in res["answer"] or "HR-ATT-001" in res["answer"]
    assert "DỰ THẢO" in res["answer"]



