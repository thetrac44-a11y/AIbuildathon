from __future__ import annotations

import io
from pathlib import Path
import docx
from fastapi.testclient import TestClient
import pytest

from app.core.security import REVOKED_JTIS, get_db_dependency
from app.db.connection import get_connection
from app.db.seed import DEV_DEFAULT_PASSWORD, seed_database
from app.main import app
from app.services import ai_rag_service
from app.services.rag_document_processor import MAX_RAG_FILE_BYTES


def _build_minimal_pdf_bytes(text: str) -> bytes:
    """Build a valid single-page PDF with extractable ASCII text (no external font deps)."""
    safe_txt = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 50 750 Td ({safe_txt}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def _build_minimal_docx_bytes(heading: str, body: str) -> bytes:
    d = docx.Document()
    d.add_heading(heading, level=1)
    d.add_paragraph(body)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture()
def sprint4_env(tmp_path: Path):
    db_file = tmp_path / "sprint4_rag.db"
    seed_database(db_path=db_file, reset=True)
    REVOKED_JTIS.clear()

    def _override_db():
        c = get_connection(db_file, readonly=False)
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db_dependency] = _override_db
    with TestClient(app) as client:
        yield client, db_file
    app.dependency_overrides.clear()


def _login(client: TestClient, username: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": username, "password": DEV_DEFAULT_PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


# =============================================================================
# 1. UPLOAD ALL 4 FORMATS (PDF, DOCX, TXT, MD), DETAIL, CHUNKS & NO PATH LEAK
# =============================================================================

def test_upload_all_four_formats_detail_chunks_and_no_storage_path_leak(sprint4_env):
    client, _ = sprint4_env
    admin = _login(client, "admin@company.vn")

    pdf_bytes = _build_minimal_pdf_bytes(
        "Chinh sach dao tao nhan su 2026: Nhan vien chinh thuc duoc ho tro ngan sach dao tao 5 trieu VND moi nam."
    )
    docx_bytes = _build_minimal_docx_bytes(
        "Quy định công tác phí 2026",
        "Nhân viên đi công tác nội địa được thanh toán phụ cấp lưu trú tối đa 1.200.000 VND mỗi đêm có hóa đơn hợp lệ.",
    )
    txt_bytes = (
        "Quy định bảo mật thông tin nội bộ 2026.\n"
        "Mọi nhân viên không được chia sẻ mật khẩu tài khoản chấm công cho người khác."
    ).encode("utf-8")
    md_bytes = (
        "# Quy chế làm việc từ xa (Hybrid)\n\n"
        "Nhân viên khối Kỹ thuật được đăng ký tối đa 2 ngày làm việc từ xa mỗi tháng sau khi Trưởng phòng duyệt."
    ).encode("utf-8")

    uploads = [
        ("Chính sách đào tạo PDF", "dao_tao_2026.pdf", pdf_bytes, "application/pdf", "PDF"),
        ("Quy định công tác DOCX", "cong_tac_2026.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "DOCX"),
        ("Quy định bảo mật TXT", "bao_mat_2026.txt", txt_bytes, "text/plain", "TXT"),
        ("Quy chế Hybrid MD", "hybrid_2026.md", md_bytes, "text/markdown", "MD"),
    ]

    created_ids: dict[str, int] = {}
    for title, fname, payload_bytes, mime, expected_ftype in uploads:
        resp = client.post(
            "/api/rag/documents/upload",
            headers=admin,
            data={"title": title, "document_type": "policy", "version_label": "v1.0", "visibility": "all"},
            files={"file": (fname, payload_bytes, mime)},
        )
        assert resp.status_code == 201, f"{expected_ftype} upload failed: {resp.text}"
        body = resp.json()
        assert body["chunk_count"] >= 1
        assert "storage_path" not in body
        assert "storage_bucket" not in body
        created_ids[expected_ftype] = body["document_id"]

    # List documents: verify metadata fields & ZERO internal storage path leakage
    list_res = client.get("/api/rag/documents", headers=admin)
    assert list_res.status_code == 200
    list_body = list_res.json()
    assert list_body["summary"]["active"] >= 4
    items_by_id = {d["document_id"]: d for d in list_body["items"]}

    for ftype, doc_id in created_ids.items():
        row = items_by_id[doc_id]
        assert row["file_type"] == ftype
        assert row["is_active"] is True
        assert row["chunk_count"] >= 1
        assert row["uploaded_by_username"] == "admin@company.vn"
        assert row["uploaded_by_name"] is not None
        assert row["uploaded_at"] is not None
        assert "storage_path" not in row
        assert "storage_bucket" not in row
        assert "storage_path" not in row.get("metadata", {})

        # Inspect detail endpoint (extracted text + chunks + indexing status)
        det = client.get(f"/api/rag/documents/{doc_id}", headers=admin)
        assert det.status_code == 200, det.text
        det_body = det.json()
        assert det_body["file_type"] == ftype
        assert det_body["indexing_state"] == "indexed"
        assert det_body["processing_error"] is None
        assert len(det_body["source_content"]) >= 20
        assert len(det_body["chunks"]) == row["chunk_count"]
        assert all(c["has_embedding"] is True for c in det_body["chunks"])
        assert "storage_path" not in det_body
        assert "storage_bucket" not in det_body

    # Filter by file_type & search query
    pdf_only = client.get("/api/rag/documents?file_type=PDF", headers=admin).json()["items"]
    assert len(pdf_only) == 1 and pdf_only[0]["document_id"] == created_ids["PDF"]

    search_hit = client.get("/api/rag/documents?search=Hybrid", headers=admin).json()["items"]
    assert any(d["document_id"] == created_ids["MD"] for d in search_hit)


# =============================================================================
# 2. SECURITY: INVALID EXT, SPOOFED SIGNATURE, OVERSIZED (>10MB), EXTRACTION ERROR
# =============================================================================

def test_invalid_files_spoofed_signatures_oversize_and_error_isolation(sprint4_env, monkeypatch):
    client, db_file = sprint4_env
    admin = _login(client, "admin@company.vn")

    baseline_count = client.get("/api/rag/documents", headers=admin).json()["total"]

    # 1. Disallowed extension (.exe)
    r_exe = client.post(
        "/api/rag/documents/upload",
        headers=admin,
        data={"title": "Malicious binary"},
        files={"file": ("malware.exe", b"MZ\x90\x00not allowed binary", "application/octet-stream")},
    )
    assert r_exe.status_code == 400

    # 2. Spoofed PDF (plain text renamed to .pdf)
    r_fake_pdf = client.post(
        "/api/rag/documents/upload",
        headers=admin,
        data={"title": "Fake PDF"},
        files={"file": ("fake.pdf", b"This is plain text pretending to be PDF!", "application/pdf")},
    )
    assert r_fake_pdf.status_code == 400
    assert "%PDF-" in r_fake_pdf.json()["detail"]

    # 3. Spoofed DOCX (plain text renamed to .docx)
    r_fake_docx = client.post(
        "/api/rag/documents/upload",
        headers=admin,
        data={"title": "Fake DOCX"},
        files={"file": ("fake.docx", b"Not a real zip archive docx file", "application/octet-stream")},
    )
    assert r_fake_docx.status_code == 400

    # 4. Spoofed TXT (actual PDF bytes renamed to .txt)
    r_spoof_txt = client.post(
        "/api/rag/documents/upload",
        headers=admin,
        data={"title": "Spoofed TXT"},
        files={"file": ("hidden.txt", _build_minimal_pdf_bytes("Spoofed content hidden inside txt"), "text/plain")},
    )
    assert r_spoof_txt.status_code == 400
    assert "PDF" in r_spoof_txt.json()["detail"]

    # 5. Oversized file (> 10 MB) -> 413 Request Entity Too Large
    oversized = b"A" * (MAX_RAG_FILE_BYTES + 256)
    r_big = client.post(
        "/api/rag/documents/upload",
        headers=admin,
        data={"title": "Too large text"},
        files={"file": ("huge.txt", oversized, "text/plain")},
    )
    assert r_big.status_code == 413

    # 6. Corrupted PDF failing text extraction -> 400, existing docs remain untouched
    r_corrupt = client.post(
        "/api/rag/documents/upload",
        headers=admin,
        data={"title": "Corrupt PDF"},
        files={"file": ("broken.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")},
    )
    assert r_corrupt.status_code == 400
    assert client.get("/api/rag/documents", headers=admin).json()["total"] == baseline_count

    # 7. Simulated mid-indexing failure -> marks doc failed with error detail, blocks activation, other docs unaffected
    def _fail_index(*args, **kwargs):
        raise ai_rag_service.EmbeddingProviderError("Simulated embedding backend timeout")

    monkeypatch.setattr(ai_rag_service, "_insert_indexed_chunks", _fail_index)
    r_fail = client.post(
        "/api/rag/documents/upload",
        headers=admin,
        data={"title": "Tài liệu lỗi embedding"},
        files={"file": ("fail_embed.txt", "Nội dung hợp lệ để kiểm thử lỗi embedding.".encode("utf-8"), "text/plain")},
    )
    assert r_fail.status_code == 502

    # Inspect failed doc via detail endpoint -> error message preserved; activation refused (400)
    docs_after = client.get("/api/rag/documents?status=failed", headers=admin).json()["items"]
    assert len(docs_after) == 1
    failed_id = docs_after[0]["document_id"]
    det_fail = client.get(f"/api/rag/documents/{failed_id}", headers=admin).json()
    assert det_fail["status"] == "failed"
    assert "Simulated embedding backend timeout" in (det_fail["processing_error"] or "")

    r_act_fail = client.patch(f"/api/rag/documents/{failed_id}/status", headers=admin, json={"is_active": True})
    assert r_act_fail.status_code == 400

    # Existing baseline active documents continue working normally
    active_docs = client.get("/api/rag/documents?status=active", headers=admin).json()["items"]
    assert len(active_docs) >= baseline_count


# =============================================================================
# 3. ACTIVATE / DEACTIVATE TOGGLE, RE-UPLOAD VERSIONING & SYNCHRONIZED DELETE
# =============================================================================

def test_toggle_active_reupload_versioning_and_synchronized_delete(sprint4_env):
    client, db_file = sprint4_env
    admin = _login(client, "admin@company.vn")
    emp = _login(client, "nv007@company.vn")

    # Upload v1 document with unique keyword
    r_v1 = client.post(
        "/api/rag/documents/upload",
        headers=admin,
        data={"title": "Quy định xe đưa đón nội bộ", "document_type": "policy", "version_label": "v1.0"},
        files={
            "file": (
                "xe_dua_don_v1.md",
                "# Xe đưa đón nhân viên\nTuyến xe buýt nội bộ tuyến Alpha khởi hành lúc 07:15 tại Cầu Giấy.".encode("utf-8"),
                "text/markdown",
            )
        },
    )
    assert r_v1.status_code == 201
    v1_id = r_v1.json()["document_id"]

    # Deactivate v1 -> excluded from RAG retrieval
    r_deact = client.patch(f"/api/rag/documents/{v1_id}/status", headers=admin, json={"is_active": False})
    assert r_deact.status_code == 200
    assert r_deact.json()["is_active"] is False
    assert r_deact.json()["new_status"] == "archived"

    search_off = client.post(
        "/api/rag/search",
        headers=emp,
        json={"question": "Tuyến xe buýt nội bộ tuyến Alpha khởi hành lúc mấy giờ?"},
    ).json()
    assert not any(c["document_id"] == v1_id for c in search_off.get("chunks", []))

    # Re-activate v1 -> searchable again!
    r_act = client.patch(f"/api/rag/documents/{v1_id}/status", headers=admin, json={"is_active": True})
    assert r_act.status_code == 200
    assert r_act.json()["is_active"] is True

    search_on = client.post(
        "/api/rag/search",
        headers=emp,
        json={"question": "Tuyến xe buýt nội bộ tuyến Alpha khởi hành lúc mấy giờ?"},
    ).json()
    assert any(c["document_id"] == v1_id for c in search_on.get("chunks", []))

    # Re-upload v2 superseding v1 -> v1 becomes archived, v2 becomes active
    r_v2 = client.post(
        "/api/rag/documents/upload",
        headers=admin,
        data={
            "title": "Quy định xe đưa đón nội bộ",
            "document_type": "policy",
            "version_label": "v1.1",
            "supersedes_document_id": str(v1_id),
        },
        files={
            "file": (
                "xe_dua_don_v1_1.md",
                "# Xe đưa đón nhân viên (Bản mới)\nTuyến xe buýt nội bộ tuyến Alpha khởi hành lúc 07:00 tại Cầu Giấy.".encode("utf-8"),
                "text/markdown",
            )
        },
    )
    assert r_v2.status_code == 201
    v2_id = r_v2.json()["document_id"]
    assert client.get(f"/api/rag/documents/{v1_id}", headers=admin).json()["is_active"] is False
    assert client.get(f"/api/rag/documents/{v2_id}", headers=admin).json()["is_active"] is True

    # Synchronized delete of v1 and v2 removes both metadata AND document_chunks completely
    for del_id in (v1_id, v2_id):
        r_del = client.delete(f"/api/rag/documents/{del_id}", headers=admin)
        assert r_del.status_code == 200
        assert r_del.json()["deleted_document_id"] == del_id
        assert r_del.json()["deleted_chunks"] >= 1
        assert client.get(f"/api/rag/documents/{del_id}", headers=admin).status_code == 404

    conn = get_connection(db_file, readonly=False)
    try:
        orphan_chunks = conn.execute(
            "SELECT COUNT(*) FROM document_chunks WHERE document_id IN (?, ?)",
            (v1_id, v2_id),
        ).fetchone()[0]
        assert orphan_chunks == 0
    finally:
        conn.close()


# =============================================================================
# 4. 5-ROLE RBAC AUTHORIZATION (ADMIN + HR WITH rag.manage; OTHERS 403; REVOCATION)
# =============================================================================

def test_five_role_rag_management_authorization_and_permission_revocation(sprint4_env):
    client, db_file = sprint4_env
    emp = _login(client, "nv007@company.vn")
    mgr = _login(client, "manager.sales@company.vn")
    exe = _login(client, "director@company.vn")
    hr = _login(client, "hr@company.vn")
    admin = _login(client, "admin@company.vn")

    docs = client.get("/api/rag/documents", headers=admin).json()["items"]
    sample_doc_id = docs[0]["document_id"]

    # Employee, Manager, Executive MUST receive 403 across ALL RAG management endpoints
    for denied_hdr in (emp, mgr, exe):
        assert client.get("/api/rag/documents", headers=denied_hdr).status_code == 403
        assert client.get(f"/api/rag/documents/{sample_doc_id}", headers=denied_hdr).status_code == 403
        assert client.get(f"/api/rag/documents/{sample_doc_id}/chunks", headers=denied_hdr).status_code == 403
        assert (
            client.post(
                "/api/rag/documents/upload",
                headers=denied_hdr,
                data={"title": "Unauthorized doc"},
                files={"file": ("unauth.txt", b"Unauthorized upload attempt content", "text/plain")},
            ).status_code
            == 403
        )
        assert (
            client.patch(f"/api/rag/documents/{sample_doc_id}/status", headers=denied_hdr, json={"is_active": False}).status_code
            == 403
        )
        assert client.post(f"/api/rag/documents/{sample_doc_id}/reindex", headers=denied_hdr).status_code == 403
        assert client.delete(f"/api/rag/documents/{sample_doc_id}", headers=denied_hdr).status_code == 403

    # HR has `rag.manage` by default -> permitted to list, inspect detail, and upload business docs
    assert client.get("/api/rag/documents", headers=hr).status_code == 200
    assert client.get(f"/api/rag/documents/{sample_doc_id}", headers=hr).status_code == 200

    hr_up = client.post(
        "/api/rag/documents/upload",
        headers=hr,
        data={"title": "Hướng dẫn nghiệp vụ HR", "document_type": "hr_handbook", "version_label": "v1.0"},
        files={"file": ("hr_guide.txt", "Hướng dẫn chấm công bù và nghỉ phép của phòng Nhân sự.".encode("utf-8"), "text/plain")},
    )
    assert hr_up.status_code == 201
    hr_doc_id = hr_up.json()["document_id"]
    assert client.delete(f"/api/rag/documents/{hr_doc_id}", headers=hr).status_code == 200

    # Revoke `rag.manage` from HR -> HR MUST immediately lose access (403)
    conn = get_connection(db_file, readonly=False)
    try:
        conn.execute(
            """
            DELETE FROM role_permissions
            WHERE role_id = (SELECT role_id FROM roles WHERE role_code = 'hr')
              AND permission_id = (SELECT permission_id FROM permissions WHERE permission_code = 'rag.manage')
            """
        )
        conn.commit()
    finally:
        conn.close()

    assert client.get("/api/rag/documents", headers=hr).status_code == 403
    assert client.get(f"/api/rag/documents/{sample_doc_id}", headers=hr).status_code == 403
    assert (
        client.patch(f"/api/rag/documents/{sample_doc_id}/status", headers=hr, json={"is_active": False}).status_code
        == 403
    )
