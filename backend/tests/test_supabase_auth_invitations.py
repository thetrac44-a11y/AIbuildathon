from __future__ import annotations

import datetime
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import REVOKED_JTIS, get_db_dependency
from app.db.connection import get_connection
from app.db.migrations import ensure_supabase_auth_schema, migrate_rbac_5_roles
from app.main import app
from app.services.supabase_auth_service import (
    SupabaseAuthError,
    SupabaseAuthService,
    SupabaseAuthUser,
    reset_supabase_auth_service,
    sanitize_auth_error,
    set_supabase_auth_service,
)


class FakeSupabaseAuthService(SupabaseAuthService):
    """In-memory cryptographic ES256 JWT + Supabase Auth Admin fake (sends ZERO real emails)."""

    def __init__(self) -> None:
        self._private_key = ec.generate_private_key(ec.SECP256R1())
        self._public_key = self._private_key.public_key()
        self._wrong_private_key = ec.generate_private_key(ec.SECP256R1())
        super().__init__(jwks_key_resolver=lambda _token: self._public_key)

        self.users_by_id: Dict[str, SupabaseAuthUser] = {}
        self.invite_calls: List[Dict[str, Any]] = []
        self.recovery_calls: List[Dict[str, Any]] = []
        self.banned_history: List[Dict[str, Any]] = []
        self.updated_history: List[Dict[str, Any]] = []
        self.deleted_ids: List[str] = []

        self.fail_next_invite_error: Optional[SupabaseAuthError] = None
        self.fail_invite_after_n: Optional[int] = None
        self._invite_counter = 0

    def is_admin_configured(self) -> bool:
        return True

    def is_jwt_verification_configured(self) -> bool:
        return True

    def mint_jwt(
        self,
        auth_user_id: str,
        *,
        email: str = "user@company.vn",
        exp_offset_seconds: int = 3600,
        iss: Optional[str] = None,
        aud: str = "authenticated",
        extra_claims: Optional[Dict[str, Any]] = None,
        use_wrong_key: bool = False,
        session_id: Optional[str] = None,
    ) -> str:
        now = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
        payload: Dict[str, Any] = {
            "sub": auth_user_id,
            "email": email,
            "aud": aud,
            "iss": iss or f"{settings.supabase_url.rstrip('/')}/auth/v1",
            "role": "authenticated",
            "iat": now,
            "exp": now + exp_offset_seconds,
            "session_id": session_id or str(uuid.uuid4()),
        }
        if extra_claims:
            payload.update(extra_claims)
        key = self._wrong_private_key if use_wrong_key else self._private_key
        return jwt.encode(payload, key, algorithm="ES256", headers={"kid": "test-es256-kid"})

    def seed_remote_user(
        self,
        email: str,
        *,
        auth_user_id: Optional[str] = None,
        confirmed: bool = False,
    ) -> SupabaseAuthUser:
        uid = auth_user_id or str(uuid.uuid4())
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        u = SupabaseAuthUser(
            id=uid,
            email=email.strip().lower(),
            email_confirmed_at=now_iso if confirmed else None,
            invited_at=now_iso,
        )
        self.users_by_id[uid] = u
        return u

    def invite_user_by_email(
        self,
        email: str,
        *,
        redirect_to: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SupabaseAuthUser:
        self._invite_counter += 1
        if self.fail_next_invite_error is not None:
            err = self.fail_next_invite_error
            self.fail_next_invite_error = None
            raise err
        if self.fail_invite_after_n is not None and self._invite_counter > self.fail_invite_after_n:
            raise SupabaseAuthError(
                "429 Too Many Requests: email rate limit exceeded",
                code="rate_limited",
                status_code=429,
            )

        norm = email.strip().lower()
        existing = next((u for u in self.users_by_id.values() if u.email == norm), None)
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        if existing is not None:
            existing.invited_at = now_iso
            user = existing
        else:
            uid = str(uuid.uuid4())
            user = SupabaseAuthUser(
                id=uid,
                email=norm,
                email_confirmed_at=None,
                invited_at=now_iso,
                user_metadata=dict(metadata or {}),
            )
            self.users_by_id[uid] = user

        self.invite_calls.append(
            {
                "email": norm,
                "redirect_to": redirect_to,
                "metadata": dict(metadata or {}),
                "auth_user_id": user.id,
            }
        )
        return user

    def get_user_by_id(self, auth_user_id: str) -> Optional[SupabaseAuthUser]:
        return self.users_by_id.get(auth_user_id)

    def list_all_users(self, *, max_pages: int = 20, per_page: int = 200) -> List[SupabaseAuthUser]:
        return list(self.users_by_id.values())

    def find_user_by_email(self, email: str, *, max_pages: int = 20) -> Optional[SupabaseAuthUser]:
        norm = email.strip().lower()
        return next((u for u in self.users_by_id.values() if u.email == norm), None)

    def update_user_by_id(self, auth_user_id: str, attributes: Dict[str, Any]) -> SupabaseAuthUser:
        user = self.users_by_id.get(auth_user_id)
        if not user:
            raise SupabaseAuthError("User not found", code="not_found", status_code=404)
        if "email" in attributes:
            user.email = str(attributes["email"]).strip().lower()
        if "ban_duration" in attributes:
            user.banned_until = None if attributes["ban_duration"] == "none" else "2099-01-01T00:00:00Z"
        self.updated_history.append({"auth_user_id": auth_user_id, "attributes": dict(attributes)})
        return user

    def set_user_banned(self, auth_user_id: str, banned: bool) -> SupabaseAuthUser:
        self.banned_history.append({"auth_user_id": auth_user_id, "banned": banned})
        return super().set_user_banned(auth_user_id, banned)

    def delete_user(self, auth_user_id: str, *, should_soft_delete: bool = False) -> None:
        self.users_by_id.pop(auth_user_id, None)
        self.deleted_ids.append(auth_user_id)

    def send_recovery_email(self, email: str, *, redirect_to: Optional[str] = None) -> bool:
        self.recovery_calls.append({"email": email.strip().lower(), "redirect_to": redirect_to})
        return True


@pytest.fixture()
def auth_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolated SQLite clone with 5-role RBAC + Supabase Auth schema + FakeSupabaseAuthService."""
    source_db = Path(__file__).resolve().parents[1] / "hr_attendance.db"
    db_path = tmp_path / "supabase_auth_test.db"
    shutil.copyfile(source_db, db_path)

    migrate_rbac_5_roles(db_path=db_path, seed_demo_accounts=True)
    conn = get_connection(db_path=db_path, readonly=False)
    ensure_supabase_auth_schema(conn)
    conn.commit()
    conn.close()

    monkeypatch.setattr(settings, "supabase_url", "https://test-project.supabase.co")
    monkeypatch.setattr(settings, "supabase_anon_key", "sb_publishable_test_anon_key")
    monkeypatch.setattr(settings, "supabase_secret_key", "sb_secret_test_never_leak")
    monkeypatch.setattr(settings, "supabase_auth_enabled", True)
    monkeypatch.setattr(settings, "auth_migration_mode", "hybrid")
    monkeypatch.setattr(settings, "supabase_invite_expiry_seconds", 86400)
    monkeypatch.setattr(settings, "supabase_smtp_configured", False)

    fake_sb = FakeSupabaseAuthService()
    set_supabase_auth_service(fake_sb)
    REVOKED_JTIS.clear()

    def _override_db():
        c = get_connection(db_path=db_path, readonly=False)
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db_dependency] = _override_db
    client = TestClient(app)

    def _legacy_login(username: str, password: str = "Demo@123") -> Dict[str, str]:
        resp = client.post("/api/auth/login", json={"username": username, "password": password})
        assert resp.status_code == 200, f"Login failed for {username}: {resp.text}"
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    try:
        yield {
            "client": client,
            "db_path": db_path,
            "fake_sb": fake_sb,
            "legacy_login": _legacy_login,
        }
    finally:
        app.dependency_overrides.clear()
        reset_supabase_auth_service()
        REVOKED_JTIS.clear()


# =============================================================================
# A. DATABASE & MIGRATION TESTS (Scenarios 1-7)
# =============================================================================

def test_01_06_07_migration_non_destructive_idempotent_and_constraints(auth_test_env):
    db_path = auth_test_env["db_path"]
    conn = get_connection(db_path=db_path, readonly=False)
    try:
        before_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        before_emps = conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
        before_hashes = conn.execute("SELECT COUNT(*) FROM users WHERE password_hash IS NOT NULL").fetchone()[0]
        before_att = conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0]

        assert before_users >= 78
        assert before_emps >= 78
        assert before_hashes == before_users

        # Scenario 6: Idempotency (running twice causes zero errors or data changes)
        ensure_supabase_auth_schema(conn)
        ensure_supabase_auth_schema(conn)
        conn.commit()

        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == before_users
        assert conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == before_emps
        assert conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0] == before_att

        # Scenario 2: password_hash nullable for newly invited Supabase Auth account
        conn.execute(
            """
            INSERT INTO employees (
                employee_id, full_name, department_id, position, start_date, role, employment_status, email
            ) VALUES ('NV901', 'Test Nullable', 'DEPT_TECH', 'Engineer', '2026-11-01', 'employee', 'active', 'nv901@company.vn')
            """
        )
        shared_uuid = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO users (user_id, username, password_hash, employee_id, is_active, auth_user_id, auth_status)
            VALUES ('USR901', 'nv901@company.vn', NULL, 'NV901', 1, ?, 'invitation_pending')
            """,
            (shared_uuid,),
        )
        conn.commit()
        saved = conn.execute("SELECT password_hash, auth_user_id, auth_status FROM users WHERE user_id = 'USR901'").fetchone()
        assert saved["password_hash"] is None
        assert saved["auth_user_id"] == shared_uuid

        # Scenario 3: UNIQUE constraint on auth_user_id (1:1 mapping)
        conn.execute(
            """
            INSERT INTO employees (
                employee_id, full_name, department_id, position, start_date, role, employment_status, email
            ) VALUES ('NV902', 'Test Dup Auth', 'DEPT_TECH', 'Engineer', '2026-11-01', 'employee', 'active', 'nv902@company.vn')
            """
        )
        with pytest.raises(Exception):
            conn.execute(
                """
                INSERT INTO users (user_id, username, password_hash, employee_id, is_active, auth_user_id, auth_status)
                VALUES ('USR902', 'nv902@company.vn', NULL, 'NV902', 1, ?, 'invitation_pending')
                """,
                (shared_uuid,),
            )
        conn.rollback()

        # Scenario 4: account_invitations CHECK constraint rejects invalid status
        with pytest.raises(Exception):
            conn.execute(
                """
                INSERT INTO account_invitations (user_id, email, invitation_status)
                VALUES ('USR901', 'nv901@company.vn', 'bogus_status')
                """
            )
        conn.rollback()
    finally:
        conn.close()

    # Scenario 7: Existing legacy login still works in hybrid mode
    headers = auth_test_env["legacy_login"]("hr@company.vn")
    me = auth_test_env["client"].get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["auth_provider"] == "legacy"
    assert me.json()["auth_status"] == "legacy"


def test_05_dry_run_migration_audit_sends_zero_emails(auth_test_env):
    client = auth_test_env["client"]
    fake_sb = auth_test_env["fake_sb"]
    db_path = auth_test_env["db_path"]

    # Create 1 unlinked employee and 1 orphan Supabase Auth user matching an existing legacy email
    conn = get_connection(db_path=db_path, readonly=False)
    conn.execute(
        """
        INSERT INTO employees (
            employee_id, full_name, department_id, position, start_date, role, employment_status, email
        ) VALUES ('NV999', 'Unlinked Emp', 'DEPT_TECH', 'QA', '2026-11-01', 'employee', 'active', 'nv999@company.vn')
        """
    )
    sample_user = conn.execute("SELECT user_id, username FROM users WHERE LOWER(username) = 'nv007@company.vn'").fetchone()
    conn.commit()
    conn.close()

    fake_sb.seed_remote_user(sample_user["username"], confirmed=True)
    fake_sb.seed_remote_user("stranger@company.vn", confirmed=True)

    admin_headers = auth_test_env["legacy_login"]("admin@company.vn")
    res = client.get("/api/accounts/migration/dry-run", headers=admin_headers)
    assert res.status_code == 200
    data = res.json()

    assert data["dry_run"] is True
    assert data["emails_sent"] == 0
    assert len(fake_sb.invite_calls) == 0
    assert data["summary"]["unlinked_employees_count"] >= 1
    assert data["summary"]["existing_unlinked_auth_users_count"] == 1
    assert data["summary"]["orphan_auth_users_count"] == 2
    assert any(e["employee_id"] == "NV999" for e in data["unlinked_employees"])
    conflict_row = next(a for a in data["accounts"] if a["user_id"] == sample_user["user_id"])
    assert conflict_row["eligibility"] == "conflict_existing_auth_user"


# =============================================================================
# B. EMPLOYEE CREATION & ACCOUNT PROVISIONING (Scenarios 8-14)
# =============================================================================

def test_08_to_14_employee_creation_and_invitation_flows(auth_test_env):
    client = auth_test_env["client"]
    fake_sb = auth_test_env["fake_sb"]
    db_path = auth_test_env["db_path"]
    hr_headers = auth_test_env["legacy_login"]("hr@company.vn")

    # Scenario 8: HR creates employee WITH create_account_and_invite=True
    r8 = client.post(
        "/api/employees",
        headers=hr_headers,
        json={
            "full_name": "Nguyễn Minh Tú",
            "department_id": "DEPT_TECH",
            "position": "Backend Engineer",
            "start_date": "2026-11-01",
            "role": "employee",
            "email": "minhtu.new@company.vn",
            "create_account_and_invite": True,
        },
    )
    assert r8.status_code == 201, r8.text
    b8 = r8.json()
    assert b8["account"]["account_created"] is True
    assert b8["invitation"]["sent"] is True
    assert b8["invitation"]["auth_status"] == "invitation_pending"
    assert len(fake_sb.invite_calls) == 1
    # Ensure RBAC role is NEVER trusted/placed inside Supabase user_metadata
    assert "role" not in fake_sb.invite_calls[0]["metadata"]

    conn = get_connection(db_path=db_path, readonly=True)
    u8 = conn.execute("SELECT password_hash, auth_user_id, auth_status FROM users WHERE LOWER(username) = 'minhtu.new@company.vn'").fetchone()
    inv8 = conn.execute("SELECT invitation_status, resend_count FROM account_invitations WHERE LOWER(email) = 'minhtu.new@company.vn'").fetchone()
    conn.close()
    assert u8["password_hash"] is None
    assert u8["auth_user_id"] == b8["invitation"]["auth_user_id"]
    assert u8["auth_status"] == "invitation_pending"
    assert inv8["invitation_status"] == "pending"

    # Scenario 9: HR creates employee with create_account_and_invite=False
    r9 = client.post(
        "/api/employees",
        headers=hr_headers,
        json={
            "full_name": "Trần Không Tài Khoản",
            "department_id": "DEPT_TECH",
            "position": "Intern",
            "start_date": "2026-11-01",
            "role": "employee",
            "email": "noaccount@company.vn",
            "create_account_and_invite": False,
        },
    )
    assert r9.status_code == 201
    assert "account" not in r9.json()
    assert len(fake_sb.invite_calls) == 1

    # Scenario 10: HR creates employee with blank email & create_account_and_invite=True -> saves employee, no fake invite
    r10 = client.post(
        "/api/employees",
        headers=hr_headers,
        json={
            "full_name": "Lê Chưa Có Email",
            "department_id": "DEPT_TECH",
            "position": "Staff",
            "start_date": "2026-11-01",
            "role": "employee",
            "email": None,
            "create_account_and_invite": True,
        },
    )
    assert r10.status_code == 201
    assert r10.json()["account"]["account_created"] is False
    assert r10.json()["account"]["status"] == "no_email"
    assert len(fake_sb.invite_calls) == 1

    # Scenario 11: Invalid email format with create_account_and_invite=True -> 400
    r11 = client.post(
        "/api/employees",
        headers=hr_headers,
        json={
            "full_name": "Sai Email",
            "department_id": "DEPT_TECH",
            "position": "Staff",
            "start_date": "2026-11-01",
            "role": "employee",
            "email": "not-an-email",
            "create_account_and_invite": True,
        },
    )
    assert r11.status_code == 400

    # Scenario 12: Duplicate email -> 409
    r12 = client.post(
        "/api/employees",
        headers=hr_headers,
        json={
            "full_name": "Trùng Email",
            "department_id": "DEPT_TECH",
            "position": "Staff",
            "start_date": "2026-11-01",
            "role": "employee",
            "email": "minhtu.new@company.vn",
            "create_account_and_invite": True,
        },
    )
    assert r12.status_code == 409

    # Scenario 13: Supabase Auth fails during invite -> employee & user preserved, auth_status='invite_failed', secret redacted
    fake_sb.fail_next_invite_error = SupabaseAuthError(
        "SMTP timeout using sb_secret_supersecret12345 action_link=https://x.co?token=abc",
        code="email_delivery_error",
        status_code=502,
    )
    r13 = client.post(
        "/api/employees",
        headers=hr_headers,
        json={
            "full_name": "Phạm Lỗi SMTP",
            "department_id": "DEPT_TECH",
            "position": "Designer",
            "start_date": "2026-11-01",
            "role": "employee",
            "email": "smtpfail@company.vn",
            "create_account_and_invite": True,
        },
    )
    assert r13.status_code == 201
    b13 = r13.json()
    assert b13["invitation"]["sent"] is False
    assert b13["invitation"]["auth_status"] == "invite_failed"
    assert "sb_secret_" not in b13["invitation"]["error"]
    assert "action_link=" not in b13["invitation"]["error"]
    assert "[REDACTED]" in b13["invitation"]["error"]

    # Scenario 14: HR cannot create admin/executive employee
    r14 = client.post(
        "/api/employees",
        headers=hr_headers,
        json={
            "full_name": "Fake Admin",
            "department_id": "DEPT_TECH",
            "position": "Admin",
            "start_date": "2026-11-01",
            "role": "admin",
            "email": "fakeadmin@company.vn",
            "create_account_and_invite": True,
        },
    )
    assert r14.status_code == 403


# =============================================================================
# C. INVITATION LIFECYCLE, EXPIRY, REVOKE, MANUAL LINK, EMAIL SYNC (15-21)
# =============================================================================

def test_15_to_21_invitation_lifecycle_revoke_manual_link_and_email_sync(auth_test_env):
    client = auth_test_env["client"]
    fake_sb = auth_test_env["fake_sb"]
    db_path = auth_test_env["db_path"]
    admin_headers = auth_test_env["legacy_login"]("admin@company.vn")
    hr_headers = auth_test_env["legacy_login"]("hr@company.vn")

    # Pick an existing legacy employee account
    conn = get_connection(db_path=db_path, readonly=True)
    emp_u = conn.execute(
        "SELECT user_id, employee_id, username FROM users WHERE LOWER(username) = 'nv007@company.vn'"
    ).fetchone()
    conn.close()
    user_id = emp_u["user_id"]

    # Scenario 15: Send invitation for legacy account
    r15 = client.post(f"/api/accounts/{user_id}/invite", headers=admin_headers)
    assert r15.status_code == 200
    assert r15.json()["sent"] is True
    assert r15.json()["auth_status"] == "invitation_pending"
    auth_uid = r15.json()["auth_user_id"]

    # Scenario 16: Resend invitation increments resend_count
    r16 = client.post(f"/api/accounts/{user_id}/resend-invitation", headers=admin_headers)
    assert r16.status_code == 200
    assert r16.json()["sent"] is True
    assert r16.json()["resend_count"] == 1

    # Scenario 17: Expired invitation automatically transitions to invite_expired, then resend succeeds
    past_ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection(db_path=db_path, readonly=False)
    conn.execute("UPDATE account_invitations SET expires_at = ? WHERE user_id = ?", (past_ts, user_id))
    conn.commit()
    conn.close()

    hist_expired = client.get(f"/api/accounts/{user_id}/invitations", headers=admin_headers)
    assert hist_expired.status_code == 200
    assert hist_expired.json()["auth_status"] == "invite_expired"
    assert hist_expired.json()["items"][0]["invitation_status"] == "expired"

    r17_resend = client.post(f"/api/accounts/{user_id}/resend-invitation", headers=admin_headers)
    assert r17_resend.status_code == 200
    assert r17_resend.json()["sent"] is True
    assert r17_resend.json()["auth_status"] == "invitation_pending"
    assert r17_resend.json()["resend_count"] == 2

    # Scenario 19: Revoke pending invitation cleans up unconfirmed auth user & restores legacy
    r19 = client.post(
        f"/api/accounts/{user_id}/revoke-invitation",
        headers=admin_headers,
        json={"delete_pending_auth_user": True, "reason": "Wrong timing"},
    )
    assert r19.status_code == 200
    assert r19.json()["auth_status"] == "legacy"
    assert r19.json()["deleted_pending_auth_user"] is True
    assert auth_uid in fake_sb.deleted_ids

    # Scenario 20: Existing unlinked auth.users account -> NEVER auto-links! Admin manual link only!
    remote_existing = fake_sb.seed_remote_user(emp_u["username"], confirmed=True)
    r20_conflict = client.post(f"/api/accounts/{user_id}/invite", headers=admin_headers)
    assert r20_conflict.status_code == 200  # non-raising endpoint returns failed payload
    assert r20_conflict.json()["sent"] is False
    assert r20_conflict.json()["error_code"] == "existing_auth_user_conflict"

    # HR gets 403 trying manual link
    r20_hr = client.post(
        f"/api/accounts/{user_id}/link-auth-user",
        headers=hr_headers,
        json={"auth_user_id": remote_existing.id, "confirm_identity_verified": True},
    )
    assert r20_hr.status_code == 403

    # Admin without confirm_identity_verified gets 400
    r20_no_confirm = client.post(
        f"/api/accounts/{user_id}/link-auth-user",
        headers=admin_headers,
        json={"auth_user_id": remote_existing.id, "confirm_identity_verified": False},
    )
    assert r20_no_confirm.status_code == 400

    # Admin with confirm_identity_verified links safely -> active!
    r20_ok = client.post(
        f"/api/accounts/{user_id}/link-auth-user",
        headers=admin_headers,
        json={"auth_user_id": remote_existing.id, "confirm_identity_verified": True},
    )
    assert r20_ok.status_code == 200
    assert r20_ok.json()["auth_status"] == "active"

    # Scenario 18: Cannot invite/resend an already active account -> 409
    r18 = client.post(f"/api/accounts/{user_id}/resend-invitation", headers=admin_headers)
    assert r18.status_code == 409

    # Scenario 21: Editing employees.email via PATCH /api/employees does NOT silently change auth email & warns mismatch
    r21_patch = client.patch(
        f"/api/employees/{emp_u['employee_id']}",
        headers=hr_headers,
        json={"email": "new.profile.email@company.vn"},
    )
    assert r21_patch.status_code == 200
    assert r21_patch.json()["email_mismatch"] is True
    assert fake_sb.get_user_by_id(remote_existing.id).email == "nv007@company.vn"

    # Explicit change-email syncs employees, users, and Supabase Auth with email_confirm=False
    r21_sync = client.post(
        f"/api/accounts/{user_id}/change-email",
        headers=admin_headers,
        json={"new_email": "new.profile.email@company.vn", "sync_supabase_auth": True},
    )
    assert r21_sync.status_code == 200
    assert r21_sync.json()["supabase_synced"] is True
    assert fake_sb.updated_history[-1]["attributes"] == {
        "email": "new.profile.email@company.vn",
        "email_confirm": False,
    }


# =============================================================================
# D. FIRST-TIME PASSWORD ACTIVATION & LEGACY CUTOVER (Scenarios 22-29)
# =============================================================================

def test_22_to_29_first_password_activation_and_legacy_revocation(auth_test_env):
    client = auth_test_env["client"]
    fake_sb = auth_test_env["fake_sb"]
    db_path = auth_test_env["db_path"]

    # 1. Existing legacy manager gets a legacy JWT BEFORE migration
    legacy_headers = auth_test_env["legacy_login"]("manager.sales@company.vn")
    assert client.get("/api/auth/me", headers=legacy_headers).status_code == 200

    conn = get_connection(db_path=db_path, readonly=True)
    mgr_u = conn.execute("SELECT user_id FROM users WHERE LOWER(username) = 'manager.sales@company.vn'").fetchone()
    conn.close()

    admin_headers = auth_test_env["legacy_login"]("admin@company.vn")
    inv_res = client.post(f"/api/accounts/{mgr_u['user_id']}/invite", headers=admin_headers)
    assert inv_res.status_code == 200 and inv_res.json()["sent"] is True
    mgr_auth_id = inv_res.json()["auth_user_id"]

    sb_token = fake_sb.mint_jwt(mgr_auth_id, email="manager.sales@company.vn")
    sb_headers = {"Authorization": f"Bearer {sb_token}"}

    # Scenario 22: Before activation, invited user CANNOT access business endpoints -> 403
    assert client.get("/api/auth/me", headers=sb_headers).status_code == 403
    assert client.get("/api/dashboard/summary", headers=sb_headers).status_code == 403

    # Scenario 23: Invited user CAN access /api/auth/invitation-session
    sess_res = client.get("/api/auth/invitation-session", headers=sb_headers)
    assert sess_res.status_code == 200
    assert sess_res.json()["already_active"] is False
    assert sess_res.json()["role"] == "manager"

    # Scenario 24: Complete invitation activates account & disables legacy login immediately
    comp_res = client.post("/api/auth/complete-invitation", headers=sb_headers)
    assert comp_res.status_code == 200
    assert comp_res.json()["already_active"] is False
    assert comp_res.json()["user"]["auth_status"] == "active"
    assert comp_res.json()["user"]["auth_provider"] == "supabase"
    assert comp_res.json()["user"]["role"] == "manager"

    # Scenario 25: Calling complete-invitation a second time is idempotent
    comp_res2 = client.post("/api/auth/complete-invitation", headers=sb_headers)
    assert comp_res2.status_code == 200
    assert comp_res2.json()["already_active"] is True

    # Now Supabase JWT accesses protected APIs seamlessly!
    me_sb = client.get("/api/auth/me", headers=sb_headers)
    assert me_sb.status_code == 200
    assert me_sb.json()["auth_provider"] == "supabase"

    # Scenario 27: Legacy login with old password is now rejected 403!
    old_login = client.post("/api/auth/login", json={"username": "manager.sales@company.vn", "password": "Demo@123"})
    assert old_login.status_code == 403

    # Scenario 28: Previously issued legacy JWT is immediately rejected 401!
    old_token_call = client.get("/api/auth/me", headers=legacy_headers)
    assert old_token_call.status_code == 401

    # Scenario 26: Revoked invitation cannot complete activation
    hr_headers = auth_test_env["legacy_login"]("hr@company.vn")
    new_emp = client.post(
        "/api/employees",
        headers=hr_headers,
        json={
            "full_name": "Nhân Viên Bị Thu Hồi",
            "department_id": "DEPT_TECH",
            "position": "Dev",
            "start_date": "2026-11-01",
            "role": "employee",
            "email": "revoked.user@company.vn",
            "create_account_and_invite": True,
        },
    ).json()
    revoked_auth_id = new_emp["invitation"]["auth_user_id"]
    revoked_user_id = new_emp["account"]["user_id"]
    rev_res = client.post(
        f"/api/accounts/{revoked_user_id}/revoke-invitation",
        headers=admin_headers,
        json={"delete_pending_auth_user": False},  # Keep auth_user_id linked to test invitation-status guard
    )
    assert rev_res.status_code == 200
    rev_token = fake_sb.mint_jwt(revoked_auth_id, email="revoked.user@company.vn")
    assert client.post("/api/auth/complete-invitation", headers={"Authorization": f"Bearer {rev_token}"}).status_code == 403


# =============================================================================
# E. CRYPTOGRAPHIC JWT VERIFICATION, 5-ROLE RBAC, LOCK, LOGOUT, CUTOVER (30-40)
# =============================================================================

def test_30_to_35_jwt_cryptographic_verification_and_spoof_protection(auth_test_env):
    client = auth_test_env["client"]
    fake_sb = auth_test_env["fake_sb"]
    db_path = auth_test_env["db_path"]

    # Activate nv007@company.vn on Supabase Auth
    conn = get_connection(db_path=db_path, readonly=False)
    emp_auth_id = str(uuid.uuid4())
    conn.execute(
        """
        UPDATE users
        SET auth_user_id = ?, auth_status = 'active', activated_at = '2026-11-01 08:00:00',
            legacy_login_disabled_at = '2026-11-01 08:00:00'
        WHERE LOWER(username) = 'nv007@company.vn'
        """,
        (emp_auth_id,),
    )
    conn.commit()
    conn.close()

    # Scenario 30: Valid ES256 JWT passes
    valid_jwt = fake_sb.mint_jwt(emp_auth_id, email="nv007@company.vn")
    r30 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {valid_jwt}"})
    assert r30.status_code == 200
    assert r30.json()["role"] == "employee"
    assert r30.json()["auth_provider"] == "supabase"

    # Scenario 31: Forged JWT signed with wrong key -> 401
    forged = fake_sb.mint_jwt(emp_auth_id, use_wrong_key=True)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401

    # Scenario 32: Expired JWT -> 401
    expired = fake_sb.mint_jwt(emp_auth_id, exp_offset_seconds=-120)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    # Scenario 33: Wrong issuer / wrong audience -> 401
    wrong_iss = fake_sb.mint_jwt(emp_auth_id, iss="https://evil.supabase.co/auth/v1")
    wrong_aud = fake_sb.mint_jwt(emp_auth_id, aud="service_role")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {wrong_iss}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {wrong_aud}"}).status_code == 401

    # Scenario 34: Valid JWT with unlinked auth_user_id (even with matching hr@company.vn email!) -> 403 NEVER auto-link
    unlinked_jwt = fake_sb.mint_jwt(str(uuid.uuid4()), email="hr@company.vn")
    r34 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {unlinked_jwt}"})
    assert r34.status_code == 403

    # Scenario 35: Spoofed user_metadata.role="admin" is IGNORED; DB role employee enforced
    spoof_jwt = fake_sb.mint_jwt(
        emp_auth_id,
        email="nv007@company.vn",
        extra_claims={"user_metadata": {"role": "admin"}, "app_metadata": {"role": "admin"}},
    )
    r35_me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {spoof_jwt}"})
    assert r35_me.status_code == 200
    assert r35_me.json()["role"] == "employee"
    assert client.get("/api/accounts", headers={"Authorization": f"Bearer {spoof_jwt}"}).status_code == 403
    assert client.get("/api/rbac/roles", headers={"Authorization": f"Bearer {spoof_jwt}"}).status_code == 403
    assert client.get("/api/accounts/migration/dry-run", headers={"Authorization": f"Bearer {spoof_jwt}"}).status_code == 403


def test_36_to_39_five_roles_rbac_lock_logout_and_supabase_only(auth_test_env, monkeypatch: pytest.MonkeyPatch):
    client = auth_test_env["client"]
    fake_sb = auth_test_env["fake_sb"]
    db_path = auth_test_env["db_path"]

    role_emails = {
        "employee": "nv007@company.vn",
        "manager": "manager.sales@company.vn",
        "hr": "hr@company.vn",
        "executive": "director@company.vn",
        "admin": "admin@company.vn",
    }
    role_headers: Dict[str, Dict[str, str]] = {}
    role_user_ids: Dict[str, str] = {}

    conn = get_connection(db_path=db_path, readonly=False)
    for role_code, em in role_emails.items():
        ru = fake_sb.seed_remote_user(em, confirmed=True)
        conn.execute(
            """
            UPDATE users
            SET auth_user_id = ?, auth_status = 'active', activated_at = '2026-11-01 08:00:00',
                legacy_login_disabled_at = '2026-11-01 08:00:00'
            WHERE LOWER(username) = ?
            """,
            (ru.id, em),
        )
        u_row = conn.execute("SELECT user_id FROM users WHERE LOWER(username) = ?", (em,)).fetchone()
        role_user_ids[role_code] = u_row["user_id"]
        tok = fake_sb.mint_jwt(ru.id, email=em)
        role_headers[role_code] = {"Authorization": f"Bearer {tok}"}
    conn.commit()
    conn.close()

    # Scenario 36: Verify exact 5-role RBAC matrix over Supabase JWT
    assert client.get("/api/profile", headers=role_headers["employee"]).status_code == 200
    assert client.get("/api/employees", headers=role_headers["employee"]).status_code == 403
    assert client.get("/api/employees", headers=role_headers["manager"]).status_code == 200
    assert client.get("/api/accounts", headers=role_headers["manager"]).status_code == 403
    assert client.get("/api/accounts", headers=role_headers["hr"]).status_code == 200
    assert client.get("/api/accounts/migration/dry-run", headers=role_headers["hr"]).status_code == 403
    assert client.get("/api/dashboard/summary", headers=role_headers["executive"]).status_code == 200
    assert client.get("/api/accounts", headers=role_headers["executive"]).status_code == 403
    assert client.get("/api/accounts/migration/dry-run", headers=role_headers["admin"]).status_code == 200
    assert client.get("/api/dashboard/summary", headers=role_headers["admin"]).status_code == 403

    # Scenario 37: Locking Supabase user disables access immediately & bans on Supabase Auth
    lock_res = client.patch(
        f"/api/accounts/{role_user_ids['employee']}",
        headers=role_headers["admin"],
        json={"is_active": False},
    )
    assert lock_res.status_code == 200
    assert lock_res.json()["account"]["auth_status"] == "disabled"
    assert any(b["banned"] is True for b in fake_sb.banned_history)
    assert client.get("/api/auth/me", headers=role_headers["employee"]).status_code == 403

    # Scenario 38: Logout revokes Supabase JWT server-side
    out_res = client.post("/api/auth/logout", headers=role_headers["manager"])
    assert out_res.status_code == 200
    assert client.get("/api/auth/me", headers=role_headers["manager"]).status_code == 401

    # Scenario 39: AUTH_MIGRATION_MODE=supabase_only blocks legacy login & legacy JWTs
    monkeypatch.setattr(settings, "auth_migration_mode", "supabase_only")
    assert client.post("/api/auth/login", json={"username": "nv005@company.vn", "password": "Demo@123"}).status_code == 403
    assert client.get("/api/auth/me", headers=role_headers["admin"]).status_code == 200


def test_40_bulk_migration_preview_confirm_and_rate_limit_stop(auth_test_env):
    client = auth_test_env["client"]
    fake_sb = auth_test_env["fake_sb"]
    admin_headers = auth_test_env["legacy_login"]("admin@company.vn")

    dry = client.get("/api/accounts/migration/dry-run", headers=admin_headers).json()
    eligible_ids = [a["user_id"] for a in dry["accounts"] if a["eligibility"] == "eligible"][:3]
    assert len(eligible_ids) == 3

    # Preview (confirm=False) sends ZERO emails
    prev = client.post(
        "/api/accounts/migration/bulk-invite",
        headers=admin_headers,
        json={"user_ids": eligible_ids, "confirm": False},
    )
    assert prev.status_code == 200
    assert prev.json()["confirmed"] is False
    assert prev.json()["emails_sent"] == 0
    assert prev.json()["eligible_count"] == 3
    assert len(fake_sb.invite_calls) == 0

    # Confirm=True with simulated rate limit after 1st invite stops batch safely
    fake_sb.fail_invite_after_n = 1
    run = client.post(
        "/api/accounts/migration/bulk-invite",
        headers=admin_headers,
        json={"user_ids": eligible_ids, "confirm": True, "delay_ms": 0},
    )
    assert run.status_code == 200
    body = run.json()
    assert body["confirmed"] is True
    assert body["emails_sent"] == 1
    assert body["rate_limited_stopped"] is True
    assert any(r["status"] == "deferred_rate_limit" for r in body["results"])


# =============================================================================
# F. PASSWORD RECOVERY, PUBLIC CONFIG & SECRET REDACTION (Scenarios 41-43)
# =============================================================================

def test_41_to_43_forgot_password_anti_enumeration_public_config_and_redaction(auth_test_env):
    client = auth_test_env["client"]
    fake_sb = auth_test_env["fake_sb"]

    # Scenario 41: Anti-enumeration — identical response for registered vs non-existent email
    r_real = client.post("/api/auth/forgot-password", json={"email": "hr@company.vn"})
    r_fake = client.post("/api/auth/forgot-password", json={"email": "doesnotexist999@company.vn"})
    assert r_real.status_code == 200
    assert r_fake.status_code == 200
    assert r_real.json() == r_fake.json()
    assert len(fake_sb.recovery_calls) == 2

    # Scenario 42: Public config NEVER leaks secret key or JWT secret
    cfg = client.get("/api/auth/config")
    assert cfg.status_code == 200
    text = cfg.text
    assert "sb_secret_" not in text
    assert "jwt_secret" not in text.lower()
    assert cfg.json()["supabase_anon_key"] == "sb_publishable_test_anon_key"
    assert cfg.json()["auth_migration_mode"] == "hybrid"

    # Scenario 43: Error sanitizer strips secrets, JWTs, and action_links
    cleaned = sanitize_auth_error(
        "Failed with sb_secret_abc123456 and eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiIxIn0.sig and action_link=https://x.io/verify?token=secret123"
    )
    assert "sb_secret_" not in cleaned
    assert "eyJhbGci" not in cleaned
    assert "secret123" not in cleaned
    assert "[REDACTED]" in cleaned
