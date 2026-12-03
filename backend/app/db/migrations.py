from __future__ import annotations

import argparse
import datetime
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
import bcrypt

from app.core.permissions import (
    DEFAULT_KIOSK_DEVICES,
    DEFAULT_RAG_DOCUMENTS,
    DEFAULT_ROLE_PERMISSIONS,
    DEFAULT_SYSTEM_SETTINGS,
    PERMISSION_CATALOG,
    ROLE_CATALOG,
)
from app.db.connection import get_connection, is_postgres_connection

DEV_DEFAULT_PASSWORD = os.getenv("DEV_SEED_PASSWORD", "Demo@123")


def _sqlite_table_exists(conn: Any, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _sqlite_column_names(conn: Any, table_name: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {r["name"] for r in rows}


def _sqlite_table_sql(conn: Any, table_name: str) -> str:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name = ?",
        (table_name,),
    ).fetchone()
    return str(row["sql"] or "") if row else ""


def _ensure_sqlite_rbac_schema(conn: Any) -> Dict[str, Any]:
    """Non-destructively upgrade an existing SQLite database to 5-role RBAC + extended audit/admin tables."""
    changes: List[str] = []

    # 0. Crash-recovery guard: if a previous interrupted migration left legacy staging tables, restore rows safely
    if _sqlite_table_exists(conn, "_employees_legacy_3role"):
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("PRAGMA legacy_alter_table = ON;")
        cur_cnt = conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
        if cur_cnt == 0:
            conn.execute(
                """
                INSERT OR IGNORE INTO employees (
                    employee_id, full_name, department_id, position, manager_id,
                    start_date, annual_leave_balance, role, employment_status, email, phone
                )
                SELECT
                    employee_id, full_name, department_id, position, manager_id,
                    start_date, annual_leave_balance, role, employment_status, email, phone
                FROM _employees_legacy_3role
                """
            )
        conn.execute("DROP TABLE _employees_legacy_3role;")
        conn.execute("PRAGMA legacy_alter_table = OFF;")
        conn.execute("PRAGMA foreign_keys = ON;")
        changes.append("recovered rows safely from _employees_legacy_3role")

    if _sqlite_table_exists(conn, "_query_audit_log_legacy"):
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("PRAGMA legacy_alter_table = ON;")
        qa_cols = _sqlite_column_names(conn, "_query_audit_log_legacy")
        cur_qa = conn.execute("SELECT COUNT(*) FROM query_audit_log").fetchone()[0]
        if cur_qa == 0:
            qt_expr = "query_type" if "query_type" in qa_cols else "'ai_sql'"
            sc_expr = "scope" if "scope" in qa_cols else "CASE WHEN role IN ('hr', 'executive') THEN 'all' WHEN role = 'manager' THEN 'department' WHEN role = 'admin' THEN 'system' ELSE 'self' END"
            ok_expr = "success" if "success" in qa_cols else "CASE WHEN status = 'success' THEN 1 ELSE 0 END"
            conn.execute(
                f"""
                INSERT OR IGNORE INTO query_audit_log (
                    id, asked_at, user_id, role, question, query_type, tool_name, sql_text, scope, row_count, success, status
                )
                SELECT
                    id, asked_at, user_id, role, question, {qt_expr}, tool_name, sql_text, {sc_expr}, row_count, {ok_expr}, status
                FROM _query_audit_log_legacy
                """
            )
        conn.execute("DROP TABLE _query_audit_log_legacy;")
        conn.execute("PRAGMA legacy_alter_table = OFF;")
        conn.execute("PRAGMA foreign_keys = ON;")
        changes.append("recovered rows safely from _query_audit_log_legacy")

    # 1. Upgrade employees table CHECK constraint if it still only has 3 roles
    if _sqlite_table_exists(conn, "employees"):
        emp_sql = _sqlite_table_sql(conn, "employees")
        if "'executive'" not in emp_sql or "'admin'" not in emp_sql:
            conn.execute("PRAGMA foreign_keys = OFF;")
            conn.execute("PRAGMA legacy_alter_table = ON;")
            conn.execute("ALTER TABLE employees RENAME TO _employees_legacy_3role;")
            conn.execute(
                """
                CREATE TABLE employees (
                    employee_id TEXT PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    department_id TEXT NOT NULL,
                    position TEXT NOT NULL,
                    manager_id TEXT NULL,
                    start_date TEXT NOT NULL,
                    annual_leave_balance REAL NOT NULL DEFAULT 12.0 CHECK (annual_leave_balance >= 0),
                    role TEXT NOT NULL CHECK (role IN ('employee', 'manager', 'hr', 'executive', 'admin')),
                    employment_status TEXT NOT NULL DEFAULT 'active' CHECK (employment_status IN ('active', 'inactive', 'terminated')),
                    email TEXT UNIQUE,
                    phone TEXT NULL,
                    FOREIGN KEY (department_id) REFERENCES departments(department_id) ON UPDATE CASCADE ON DELETE RESTRICT,
                    FOREIGN KEY (manager_id) REFERENCES employees(employee_id) ON UPDATE CASCADE ON DELETE SET NULL
                )
                """
            )
            conn.execute(
                """
                INSERT INTO employees (
                    employee_id, full_name, department_id, position, manager_id,
                    start_date, annual_leave_balance, role, employment_status, email, phone
                )
                SELECT
                    employee_id, full_name, department_id, position, manager_id,
                    start_date, annual_leave_balance, role, employment_status, email, phone
                FROM _employees_legacy_3role
                """
            )
            conn.execute("DROP TABLE _employees_legacy_3role;")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_employees_dept ON employees(department_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_employees_role ON employees(role);")
            conn.execute("PRAGMA legacy_alter_table = OFF;")
            conn.execute("PRAGMA foreign_keys = ON;")
            changes.append("upgraded employees.role CHECK constraint to 5 roles (preserving all rows)")

    # 2. Upgrade query_audit_log CHECK constraint and add query_type, scope, success columns
    if _sqlite_table_exists(conn, "query_audit_log"):
        qa_sql = _sqlite_table_sql(conn, "query_audit_log")
        qa_cols = _sqlite_column_names(conn, "query_audit_log")
        if "'executive'" not in qa_sql or "'admin'" not in qa_sql:
            conn.execute("PRAGMA foreign_keys = OFF;")
            conn.execute("PRAGMA legacy_alter_table = ON;")
            conn.execute("ALTER TABLE query_audit_log RENAME TO _query_audit_log_legacy;")
            conn.execute(
                """
                CREATE TABLE query_audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    asked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('employee', 'manager', 'hr', 'executive', 'admin')),
                    question TEXT NOT NULL,
                    query_type TEXT NOT NULL DEFAULT 'ai_sql',
                    tool_name TEXT NULL,
                    sql_text TEXT NULL,
                    scope TEXT NOT NULL DEFAULT 'self',
                    row_count INTEGER NOT NULL DEFAULT 0,
                    success INTEGER NOT NULL DEFAULT 1 CHECK (success IN (0, 1)),
                    status TEXT NOT NULL CHECK (status IN ('success', 'blocked', 'error', 'insufficient_data'))
                )
                """
            )
            qt_expr = "query_type" if "query_type" in qa_cols else "'ai_sql'"
            sc_expr = "scope" if "scope" in qa_cols else "CASE WHEN role IN ('hr', 'executive') THEN 'all' WHEN role = 'manager' THEN 'department' WHEN role = 'admin' THEN 'system' ELSE 'self' END"
            ok_expr = "success" if "success" in qa_cols else "CASE WHEN status = 'success' THEN 1 ELSE 0 END"
            conn.execute(
                f"""
                INSERT INTO query_audit_log (
                    id, asked_at, user_id, role, question, query_type, tool_name, sql_text, scope, row_count, success, status
                )
                SELECT
                    id, asked_at, user_id, role, question, {qt_expr}, tool_name, sql_text, {sc_expr}, row_count, {ok_expr}, status
                FROM _query_audit_log_legacy
                """
            )
            conn.execute("DROP TABLE _query_audit_log_legacy;")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_query_audit_asked ON query_audit_log(asked_at);")
            conn.execute("PRAGMA legacy_alter_table = OFF;")
            conn.execute("PRAGMA foreign_keys = ON;")
            changes.append("upgraded query_audit_log CHECK + columns (preserving all rows)")
        else:
            if "query_type" not in qa_cols:
                conn.execute("ALTER TABLE query_audit_log ADD COLUMN query_type TEXT NOT NULL DEFAULT 'ai_sql';")
                changes.append("added query_audit_log.query_type")
            if "scope" not in qa_cols:
                conn.execute("ALTER TABLE query_audit_log ADD COLUMN scope TEXT NOT NULL DEFAULT 'self';")
                changes.append("added query_audit_log.scope")
            if "success" not in qa_cols:
                conn.execute("ALTER TABLE query_audit_log ADD COLUMN success INTEGER NOT NULL DEFAULT 1;")
                changes.append("added query_audit_log.success")

    # 3. Add requires_executive_approval to leave_requests + refresh core views
    if _sqlite_table_exists(conn, "leave_requests"):
        lr_cols = _sqlite_column_names(conn, "leave_requests")
        if "requires_executive_approval" not in lr_cols:
            conn.execute(
                "ALTER TABLE leave_requests ADD COLUMN requires_executive_approval INTEGER NOT NULL DEFAULT 0 CHECK (requires_executive_approval IN (0, 1));"
            )
            changes.append("added leave_requests.requires_executive_approval")
        conn.execute("DROP VIEW IF EXISTS v_employees;")
        conn.execute("DROP VIEW IF EXISTS v_anomalies;")
        conn.execute(
            """
            CREATE VIEW v_employees AS
            SELECT
                e.employee_id, e.full_name, e.department_id, d.name AS department_name,
                e.position, e.manager_id, m.full_name AS manager_name,
                e.start_date, e.annual_leave_balance, e.role, e.employment_status
            FROM employees e
            JOIN departments d ON d.department_id = e.department_id
            LEFT JOIN employees m ON m.employee_id = e.manager_id;
            """
        )
        if _sqlite_table_exists(conn, "anomalies"):
            conn.execute(
                """
                CREATE VIEW v_anomalies AS
                SELECT
                    an.anomaly_id, an.employee_id, e.full_name,
                    COALESCE(an.department_id, e.department_id) AS department_id,
                    d.name AS department_name, an.scope_type, an.rule_code, an.anomaly_type,
                    an.severity, an.period, an.evidence, an.explanation, an.review_status,
                    an.reviewed_by, an.reviewed_at, an.review_note, an.detected_at
                FROM anomalies an
                LEFT JOIN employees e ON e.employee_id = an.employee_id
                LEFT JOIN departments d ON d.department_id = COALESCE(an.department_id, e.department_id);
                """
            )

    # 4. Create normalized RBAC & Admin technical tables if not exist
    ddl_statements = [
        """
        CREATE TABLE IF NOT EXISTS roles (
            role_id INTEGER PRIMARY KEY AUTOINCREMENT,
            role_code TEXT NOT NULL UNIQUE CHECK (role_code IN ('employee', 'manager', 'hr', 'executive', 'admin')),
            role_name TEXT NOT NULL,
            description TEXT NULL,
            is_system_role INTEGER NOT NULL DEFAULT 1 CHECK (is_system_role IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS permissions (
            permission_id INTEGER PRIMARY KEY AUTOINCREMENT,
            permission_code TEXT NOT NULL UNIQUE,
            permission_name TEXT NOT NULL,
            description TEXT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS user_roles (
            user_id TEXT NOT NULL,
            role_id INTEGER NOT NULL,
            assigned_by_user_id TEXT NULL,
            assigned_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            PRIMARY KEY (user_id, role_id),
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE CASCADE,
            FOREIGN KEY (role_id) REFERENCES roles(role_id) ON UPDATE CASCADE ON DELETE RESTRICT,
            FOREIGN KEY (assigned_by_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS role_permissions (
            role_id INTEGER NOT NULL,
            permission_id INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            PRIMARY KEY (role_id, permission_id),
            FOREIGN KEY (role_id) REFERENCES roles(role_id) ON UPDATE CASCADE ON DELETE CASCADE,
            FOREIGN KEY (permission_id) REFERENCES permissions(permission_id) ON UPDATE CASCADE ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS system_settings (
            setting_key TEXT PRIMARY KEY,
            category TEXT NOT NULL DEFAULT 'general',
            setting_value TEXT NOT NULL,
            value_type TEXT NOT NULL DEFAULT 'string',
            description TEXT NULL,
            updated_by_user_id TEXT NULL,
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (updated_by_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS revoked_tokens (
            jti TEXT PRIMARY KEY,
            user_id TEXT NULL,
            revoked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            expires_at TEXT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires ON revoked_tokens(expires_at);",
        """
        CREATE TABLE IF NOT EXISTS kiosk_devices (
            kiosk_device_id TEXT PRIMARY KEY,
            device_name TEXT NOT NULL,
            location_name TEXT NULL,
            branch_name TEXT NULL,
            assigned_user_id TEXT NULL,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            last_seen_at TEXT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (assigned_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS company_documents (
            document_id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            original_file_name TEXT NOT NULL,
            storage_bucket TEXT NOT NULL DEFAULT 'hr-documents',
            storage_path TEXT NOT NULL UNIQUE,
            document_type TEXT NOT NULL DEFAULT 'policy',
            version_label TEXT NULL,
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('processing', 'active', 'archived', 'failed')),
            checksum_sha256 TEXT NULL,
            uploaded_by_user_id TEXT NULL,
            uploaded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            processed_at TEXT NULL,
            metadata TEXT NOT NULL DEFAULT '{}',
            FOREIGN KEY (uploaded_by_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS document_chunks (
            chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL,
            chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
            content TEXT NOT NULL,
            embedding_model TEXT NULL,
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            UNIQUE (document_id, chunk_index),
            FOREIGN KEY (document_id) REFERENCES company_documents(document_id) ON UPDATE CASCADE ON DELETE CASCADE
        )
        """,
    ]
    for stmt in ddl_statements:
        conn.execute(stmt)

    rag_changes = ensure_rag_phase2_schema(conn)
    changes.extend(rag_changes.get("changes", []))
    p3_changes = ensure_ai_phase3_schema(conn)
    changes.extend(p3_changes.get("changes", []))
    notif_changes = ensure_notifications_schema(conn)
    changes.extend(notif_changes.get("changes", []))
    face_changes = ensure_face_kiosk_schema(conn)
    changes.extend(face_changes.get("changes", []))
    sb_changes = ensure_supabase_auth_schema(conn)
    changes.extend(sb_changes.get("changes", []))
    ev_changes = ensure_attendance_evidence_schema(conn)
    changes.extend(ev_changes.get("changes", []))
    hl_changes = ensure_hourly_leave_schema(conn)
    changes.extend(hl_changes.get("changes", []))
    from app.db.timesheets import install_timesheets
    install_timesheets(conn)
    return {"engine": "sqlite", "changes": changes}


def ensure_notifications_schema(conn: Any) -> Dict[str, Any]:
    """Non-destructively align `notifications` table, indexes, and strict owner-only RLS (SQLite & Supabase PG).

    - Checks existing `public.notifications` on PostgreSQL before adding ONLY missing columns/indexes/RLS policies.
    - Never drops or recreates existing tables or deletes existing data.
    - Enforces owner-only SELECT/UPDATE RLS policies with NO implicit Admin cross-user read bypass.
    """
    changes: List[str] = []
    if is_postgres_connection(conn):
        exists = conn.execute(
            """
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = 'notifications'
            """
        ).fetchone()
        if not exists:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.notifications (
                    notification_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES public.users(user_id)
                        ON UPDATE CASCADE ON DELETE CASCADE,
                    notification_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    link_path TEXT,
                    related_entity_type TEXT,
                    related_entity_id TEXT,
                    priority TEXT NOT NULL DEFAULT 'normal'
                        CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
                    is_read BOOLEAN NOT NULL DEFAULT FALSE,
                    read_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    expires_at TIMESTAMPTZ,
                    dedup_key TEXT,
                    CHECK (NOT is_read OR read_at IS NOT NULL)
                )
                """
            )
            changes.append("created public.notifications (did not previously exist)")
        else:
            conn.execute("ALTER TABLE public.notifications ADD COLUMN IF NOT EXISTS link_path TEXT")
            conn.execute("ALTER TABLE public.notifications ADD COLUMN IF NOT EXISTS related_entity_type TEXT")
            conn.execute("ALTER TABLE public.notifications ADD COLUMN IF NOT EXISTS related_entity_id TEXT")
            conn.execute("ALTER TABLE public.notifications ADD COLUMN IF NOT EXISTS dedup_key TEXT")
            changes.append("aligned existing public.notifications columns (added dedup_key if missing, preserved data)")

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_notifications_user_created ON public.notifications(user_id, created_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_notifications_user_unread ON public.notifications(user_id, created_at DESC) WHERE is_read = FALSE"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_dedup_key ON public.notifications(dedup_key) WHERE dedup_key IS NOT NULL"
        )
        conn.execute("ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY")
        conn.execute("DROP POLICY IF EXISTS notifications_select_own ON public.notifications")
        conn.execute(
            """
            CREATE POLICY notifications_select_own
                ON public.notifications
                FOR SELECT
                USING (
                    user_id = COALESCE(
                        NULLIF(current_setting('app.current_user_id', true), ''),
                        NULLIF(current_setting('request.jwt.claim.sub', true), '')
                    )
                )
            """
        )
        conn.execute("DROP POLICY IF EXISTS notifications_update_own ON public.notifications")
        conn.execute(
            """
            CREATE POLICY notifications_update_own
                ON public.notifications
                FOR UPDATE
                USING (
                    user_id = COALESCE(
                        NULLIF(current_setting('app.current_user_id', true), ''),
                        NULLIF(current_setting('request.jwt.claim.sub', true), '')
                    )
                )
                WITH CHECK (
                    user_id = COALESCE(
                        NULLIF(current_setting('app.current_user_id', true), ''),
                        NULLIF(current_setting('request.jwt.claim.sub', true), '')
                    )
                )
            """
        )
        conn.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                    REVOKE ALL ON TABLE public.notifications FROM anon;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    REVOKE ALL ON TABLE public.notifications FROM authenticated;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                    GRANT ALL ON TABLE public.notifications TO service_role;
                    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role;
                END IF;
            END;
            $$
            """
        )
        changes.append("ensured public.notifications indexes & owner-only RLS policies (no admin cross-user read)")
        return {"engine": "postgresql", "changes": changes}

    if not _sqlite_table_exists(conn, "notifications"):
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                notification_type TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                link_path TEXT NULL,
                related_entity_type TEXT NULL,
                related_entity_id TEXT NULL,
                priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
                is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
                read_at TEXT NULL,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
                expires_at TEXT NULL,
                dedup_key TEXT NULL,
                CHECK (is_read = 0 OR read_at IS NOT NULL),
                FOREIGN KEY (user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE CASCADE
            )
            """
        )
        changes.append("created sqlite notifications table")
    else:
        cols = _sqlite_column_names(conn, "notifications")
        for col_name, alter_stmt in [
            ("link_path", "ALTER TABLE notifications ADD COLUMN link_path TEXT NULL"),
            ("related_entity_type", "ALTER TABLE notifications ADD COLUMN related_entity_type TEXT NULL"),
            ("related_entity_id", "ALTER TABLE notifications ADD COLUMN related_entity_id TEXT NULL"),
            ("dedup_key", "ALTER TABLE notifications ADD COLUMN dedup_key TEXT NULL"),
        ]:
            if col_name not in cols:
                conn.execute(alter_stmt)
                changes.append(f"added notifications.{col_name}")

    conn.execute("CREATE INDEX IF NOT EXISTS idx_notifications_user_created ON notifications(user_id, created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notifications_user_unread ON notifications(user_id, created_at DESC) WHERE is_read = 0")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_dedup_key ON notifications(dedup_key) WHERE dedup_key IS NOT NULL")
    changes.append("ensured sqlite notifications indexes")
    return {"engine": "sqlite", "changes": changes}


def ensure_ai_phase3_schema(conn: Any) -> Dict[str, Any]:
    """Non-destructively create user-isolated AI conversation tables for Phase 3 (SQLite & Supabase PG).

    Zero duplicate tables, zero data loss, 100% idempotent, immediate RLS + REVOKE on Supabase PostgreSQL.
    Reversible rollback (PostgreSQL):
        DROP TABLE IF EXISTS public.ai_messages;
        DROP TABLE IF EXISTS public.ai_conversations;
    """
    changes: List[str] = []
    if is_postgres_connection(conn):
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS public.ai_conversations (
                conversation_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES public.users(user_id)
                    ON UPDATE CASCADE ON DELETE CASCADE,
                title TEXT NOT NULL,
                context_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS public.ai_messages (
                message_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES public.ai_conversations(conversation_id)
                    ON UPDATE CASCADE ON DELETE CASCADE,
                user_id TEXT NOT NULL REFERENCES public.users(user_id)
                    ON UPDATE CASCADE ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                route_type TEXT,
                response_json JSONB,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_ai_conversations_user_updated ON public.ai_conversations(user_id, updated_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_ai_messages_conv_id ON public.ai_messages(conversation_id, message_id ASC)"
        )
        conn.execute("ALTER TABLE public.ai_conversations ENABLE ROW LEVEL SECURITY")
        conn.execute("ALTER TABLE public.ai_messages ENABLE ROW LEVEL SECURITY")
        conn.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                    REVOKE ALL ON TABLE public.ai_conversations, public.ai_messages FROM anon;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    REVOKE ALL ON TABLE public.ai_conversations, public.ai_messages FROM authenticated;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                    GRANT ALL ON TABLE public.ai_conversations, public.ai_messages TO service_role;
                    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role;
                END IF;
            END;
            $$
            """
        )
        changes.append("ensured public.ai_conversations & public.ai_messages (RLS + least privilege)")
        return {"engine": "postgresql", "changes": changes}

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_conversations (
            conversation_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            title TEXT NOT NULL,
            context_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_messages (
            message_id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            route_type TEXT NULL,
            response_json TEXT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (conversation_id) REFERENCES ai_conversations(conversation_id) ON UPDATE CASCADE ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ai_conversations_user_updated ON ai_conversations(user_id, updated_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ai_messages_conv_id ON ai_messages(conversation_id, message_id)"
    )
    changes.append("ensured sqlite ai_conversations & ai_messages")
    return {"engine": "sqlite", "changes": changes}


def ensure_rag_phase2_schema(conn: Any) -> Dict[str, Any]:
    """Non-destructively upgrade company_documents & document_chunks for Phase 2 RAG (SQLite & Supabase PG).

    Zero duplicate tables, zero data loss, 100% idempotent.
    Reversible rollback (PostgreSQL):
        ALTER TABLE public.company_documents
          DROP COLUMN IF EXISTS supersedes_document_id,
          DROP COLUMN IF EXISTS is_current,
          DROP COLUMN IF EXISTS effective_to,
          DROP COLUMN IF EXISTS effective_from,
          DROP COLUMN IF EXISTS visibility,
          DROP COLUMN IF EXISTS source_content;
        ALTER TABLE public.document_chunks DROP COLUMN IF EXISTS embedding_dim;
    """
    changes: List[str] = []
    if is_postgres_connection(conn):
        pg_alters = [
            ("source_content", "ALTER TABLE public.company_documents ADD COLUMN IF NOT EXISTS source_content TEXT"),
            ("visibility", "ALTER TABLE public.company_documents ADD COLUMN IF NOT EXISTS visibility TEXT NOT NULL DEFAULT 'all'"),
            ("effective_from", "ALTER TABLE public.company_documents ADD COLUMN IF NOT EXISTS effective_from DATE"),
            ("effective_to", "ALTER TABLE public.company_documents ADD COLUMN IF NOT EXISTS effective_to DATE"),
            ("is_current", "ALTER TABLE public.company_documents ADD COLUMN IF NOT EXISTS is_current SMALLINT NOT NULL DEFAULT 1"),
            (
                "supersedes_document_id",
                "ALTER TABLE public.company_documents ADD COLUMN IF NOT EXISTS supersedes_document_id BIGINT REFERENCES public.company_documents(document_id) ON UPDATE CASCADE ON DELETE SET NULL",
            ),
            ("embedding_dim", "ALTER TABLE public.document_chunks ADD COLUMN IF NOT EXISTS embedding_dim INTEGER"),
        ]
        for label, stmt in pg_alters:
            conn.execute(stmt)
            changes.append(f"ensured pg column {label}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_company_documents_active_vis ON public.company_documents(status, is_current, visibility)"
        )
        conn.execute("ALTER TABLE public.company_documents ENABLE ROW LEVEL SECURITY")
        conn.execute("ALTER TABLE public.document_chunks ENABLE ROW LEVEL SECURITY")
        return {"engine": "postgresql", "changes": changes}

    if _sqlite_table_exists(conn, "company_documents"):
        doc_cols = _sqlite_column_names(conn, "company_documents")
        sqlite_doc_alters = [
            ("source_content", "ALTER TABLE company_documents ADD COLUMN source_content TEXT NULL"),
            ("visibility", "ALTER TABLE company_documents ADD COLUMN visibility TEXT NOT NULL DEFAULT 'all'"),
            ("effective_from", "ALTER TABLE company_documents ADD COLUMN effective_from TEXT NULL"),
            ("effective_to", "ALTER TABLE company_documents ADD COLUMN effective_to TEXT NULL"),
            ("is_current", "ALTER TABLE company_documents ADD COLUMN is_current INTEGER NOT NULL DEFAULT 1"),
            ("supersedes_document_id", "ALTER TABLE company_documents ADD COLUMN supersedes_document_id INTEGER NULL"),
        ]
        for col, stmt in sqlite_doc_alters:
            if col not in doc_cols:
                conn.execute(stmt)
                changes.append(f"added company_documents.{col}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_company_documents_active_vis ON company_documents(status, is_current, visibility)"
        )

    if _sqlite_table_exists(conn, "document_chunks"):
        chk_cols = _sqlite_column_names(conn, "document_chunks")
        if "embedding_json" not in chk_cols:
            conn.execute("ALTER TABLE document_chunks ADD COLUMN embedding_json TEXT NULL")
            changes.append("added document_chunks.embedding_json")
        if "embedding_dim" not in chk_cols:
            conn.execute("ALTER TABLE document_chunks ADD COLUMN embedding_dim INTEGER NULL")
            changes.append("added document_chunks.embedding_dim")

    return {"engine": "sqlite", "changes": changes}


def _ensure_postgres_rbac_schema(conn: Any) -> Dict[str, Any]:
    """Non-destructively add missing 5-role RBAC columns & tables on Supabase PostgreSQL."""
    changes: List[str] = []

    conn.execute(
        """
        ALTER TABLE public.leave_requests
        ADD COLUMN IF NOT EXISTS requires_executive_approval SMALLINT NOT NULL DEFAULT 0
        CHECK (requires_executive_approval IN (0, 1))
        """
    )
    conn.execute(
        """
        ALTER TABLE public.query_audit_log
        ADD COLUMN IF NOT EXISTS query_type TEXT NOT NULL DEFAULT 'ai_sql'
        """
    )
    conn.execute(
        """
        ALTER TABLE public.query_audit_log
        ADD COLUMN IF NOT EXISTS scope TEXT NOT NULL DEFAULT 'self'
        """
    )
    conn.execute(
        """
        ALTER TABLE public.query_audit_log
        ADD COLUMN IF NOT EXISTS success SMALLINT NOT NULL DEFAULT 1
        CHECK (success IN (0, 1))
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS public.system_settings (
            setting_key TEXT PRIMARY KEY,
            category TEXT NOT NULL DEFAULT 'general',
            setting_value TEXT NOT NULL,
            value_type TEXT NOT NULL DEFAULT 'string',
            description TEXT,
            updated_by_user_id TEXT REFERENCES public.users(user_id)
                ON UPDATE CASCADE ON DELETE SET NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS public.revoked_tokens (
            jti TEXT PRIMARY KEY,
            user_id TEXT REFERENCES public.users(user_id)
                ON UPDATE CASCADE ON DELETE SET NULL,
            revoked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            expires_at TIMESTAMPTZ
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires ON public.revoked_tokens(expires_at)")
    conn.execute("ALTER TABLE public.system_settings ENABLE ROW LEVEL SECURITY")
    conn.execute("ALTER TABLE public.revoked_tokens ENABLE ROW LEVEL SECURITY")
    conn.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON TABLE public.system_settings, public.revoked_tokens FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                REVOKE ALL ON TABLE public.system_settings, public.revoked_tokens FROM authenticated;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                GRANT ALL ON TABLE public.system_settings, public.revoked_tokens TO service_role;
            END IF;
        END;
        $$
        """
    )
    rag_pg = ensure_rag_phase2_schema(conn)
    changes.extend(rag_pg.get("changes", []))
    p3_pg = ensure_ai_phase3_schema(conn)
    changes.extend(p3_pg.get("changes", []))
    notif_pg = ensure_notifications_schema(conn)
    changes.extend(notif_pg.get("changes", []))
    face_pg = ensure_face_kiosk_schema(conn)
    changes.extend(face_pg.get("changes", []))
    sb_pg = ensure_supabase_auth_schema(conn)
    changes.extend(sb_pg.get("changes", []))
    ev_pg = ensure_attendance_evidence_schema(conn)
    changes.extend(ev_pg.get("changes", []))
    hl_pg = ensure_hourly_leave_schema(conn)
    changes.extend(hl_pg.get("changes", []))
    from app.db.timesheets import install_timesheets
    install_timesheets(conn)
    changes.append(
        "ensured requires_executive_approval, query_audit_log extensions, system_settings (RLS), revoked_tokens (RLS), ai_conversations/ai_messages (RLS), notifications (indexes + owner-only RLS), face/kiosk device sessions & nullable kiosk_user_id, hourly leave schema & views on PostgreSQL"
    )
    return {"engine": "postgresql", "changes": changes}


def seed_rbac_and_system_defaults(conn: Any, sync_strict_role_matrix: bool = False) -> Dict[str, int]:
    """Idempotently populate roles, permissions, role_permissions, user_roles, system_settings, kiosk_devices & RAG docs."""
    pg = is_postgres_connection(conn)

    # 1. Roles (5 enterprise roles)
    for role_code, role_name, desc in ROLE_CATALOG:
        if pg:
            conn.execute(
                """
                INSERT INTO public.roles (role_code, role_name, description)
                VALUES (?, ?, ?)
                ON CONFLICT (role_code) DO UPDATE SET role_name = EXCLUDED.role_name, description = EXCLUDED.description
                """,
                (role_code, role_name, desc),
            )
        else:
            conn.execute(
                """
                INSERT OR IGNORE INTO roles (role_code, role_name, description, is_system_role)
                VALUES (?, ?, ?, 1)
                """,
                (role_code, role_name, desc),
            )

    # 2. Permissions
    for perm_code, perm_name, desc in PERMISSION_CATALOG:
        if pg:
            conn.execute(
                """
                INSERT INTO public.permissions (permission_code, permission_name, description)
                VALUES (?, ?, ?)
                ON CONFLICT (permission_code) DO UPDATE SET permission_name = EXCLUDED.permission_name, description = EXCLUDED.description
                """,
                (perm_code, perm_name, desc),
            )
        else:
            conn.execute(
                """
                INSERT OR IGNORE INTO permissions (permission_code, permission_name, description)
                VALUES (?, ?, ?)
                """,
                (perm_code, perm_name, desc),
            )

    role_ids = {
        r["role_code"]: r["role_id"]
        for r in conn.execute("SELECT role_id, role_code FROM roles").fetchall()
    }
    perm_ids = {
        r["permission_code"]: r["permission_id"]
        for r in conn.execute("SELECT permission_id, permission_code FROM permissions").fetchall()
    }

    # 3. Role -> Permissions mappings
    if sync_strict_role_matrix:
        legacy_removals = [
            ("admin", "employee.read.all"),
            ("admin", "policy.manage"),
            ("hr", "account.manage"),
            ("hr", "audit.read"),
            ("hr", "kiosk.manage"),
        ]
        for r_code, p_code in legacy_removals:
            if r_code in role_ids and p_code in perm_ids:
                conn.execute(
                    "DELETE FROM role_permissions WHERE role_id = ? AND permission_id = ?",
                    (role_ids[r_code], perm_ids[p_code]),
                )

    mapping_count = 0
    for role_code, perms in DEFAULT_ROLE_PERMISSIONS.items():
        rid = role_ids.get(role_code)
        if not rid:
            continue
        for perm_code in perms:
            pid = perm_ids.get(perm_code)
            if not pid:
                continue
            if pg:
                conn.execute(
                    """
                    INSERT INTO public.role_permissions (role_id, permission_id)
                    VALUES (?, ?)
                    ON CONFLICT (role_id, permission_id) DO NOTHING
                    """,
                    (rid, pid),
                )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                    (rid, pid),
                )
            mapping_count += 1

    # 4. Sync user_roles cleanly with employees.role
    users_with_roles = conn.execute(
        """
        SELECT u.user_id, e.role
        FROM users u
        JOIN employees e ON e.employee_id = u.employee_id
        """
    ).fetchall()
    for row in users_with_roles:
        rid = role_ids.get(row["role"])
        if not rid:
            continue
        existing = conn.execute(
            "SELECT role_id FROM user_roles WHERE user_id = ?",
            (row["user_id"],),
        ).fetchall()
        existing_rids = {e["role_id"] for e in existing}
        if rid not in existing_rids:
            conn.execute("DELETE FROM user_roles WHERE user_id = ?", (row["user_id"],))
            if pg:
                conn.execute(
                    """
                    INSERT INTO public.user_roles (user_id, role_id)
                    VALUES (?, ?)
                    ON CONFLICT (user_id, role_id) DO NOTHING
                    """,
                    (row["user_id"], rid),
                )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                    (row["user_id"], rid),
                )

    # 5. Default system settings (non-secret technical settings only)
    for key, cat, val, vtype, desc in DEFAULT_SYSTEM_SETTINGS:
        if pg:
            conn.execute(
                """
                INSERT INTO public.system_settings (setting_key, category, setting_value, value_type, description)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (setting_key) DO NOTHING
                """,
                (key, cat, val, vtype, desc),
            )
        else:
            conn.execute(
                """
                INSERT OR IGNORE INTO system_settings (setting_key, category, setting_value, value_type, description)
                VALUES (?, ?, ?, ?, ?)
                """,
                (key, cat, val, vtype, desc),
            )

    # 6. Default Kiosk devices
    for dev_id, name, loc, branch, is_act in DEFAULT_KIOSK_DEVICES:
        if pg:
            conn.execute(
                """
                INSERT INTO public.kiosk_devices (kiosk_device_id, device_name, location_name, branch_name, is_active)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (kiosk_device_id) DO NOTHING
                """,
                (dev_id, name, loc, branch, bool(is_act)),
            )
        else:
            conn.execute(
                """
                INSERT OR IGNORE INTO kiosk_devices (kiosk_device_id, device_name, location_name, branch_name, is_active)
                VALUES (?, ?, ?, ?, ?)
                """,
                (dev_id, name, loc, branch, is_act),
            )

    # 7. Default RAG documents metadata + sample chunks
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    admin_user = conn.execute("SELECT user_id FROM users WHERE LOWER(username) = 'admin@company.vn'").fetchone()
    uploader_id = admin_user["user_id"] if admin_user else None

    for title, fname, bucket, spath, dtype, ver, dstatus in DEFAULT_RAG_DOCUMENTS:
        existing_doc = conn.execute(
            "SELECT document_id FROM company_documents WHERE storage_path = ?",
            (spath,),
        ).fetchone()
        if not existing_doc:
            meta_val = json.dumps({"source": "seed", "chunks_indexed": 1}, ensure_ascii=False)
            if pg:
                cur = conn.execute(
                    """
                    INSERT INTO public.company_documents (
                        title, original_file_name, storage_bucket, storage_path, document_type,
                        version_label, status, uploaded_by_user_id, processed_at, metadata
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?::jsonb)
                    """,
                    (title, fname, bucket, spath, dtype, ver, dstatus, uploader_id, now_str, meta_val),
                )
                doc_id = cur.lastrowid
                if doc_id:
                    conn.execute(
                        """
                        INSERT INTO public.document_chunks (document_id, chunk_index, content, embedding_model, metadata)
                        VALUES (?, 0, ?, 'local_bm25_hybrid', '{"section": "summary"}'::jsonb)
                        ON CONFLICT (document_id, chunk_index) DO NOTHING
                        """,
                        (doc_id, f"{title}: Tài liệu chuẩn doanh nghiệp phiên bản {ver} đã được nạp vào kho tri thức RAG."),
                    )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO company_documents (
                        title, original_file_name, storage_bucket, storage_path, document_type,
                        version_label, status, uploaded_by_user_id, processed_at, metadata
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (title, fname, bucket, spath, dtype, ver, dstatus, uploader_id, now_str, meta_val),
                )
                doc_id = cur.lastrowid
                if doc_id:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO document_chunks (document_id, chunk_index, content, embedding_model, metadata)
                        VALUES (?, 0, ?, 'local_bm25_hybrid', '{"section": "summary"}')
                        """,
                        (doc_id, f"{title}: Tài liệu chuẩn doanh nghiệp phiên bản {ver} đã được nạp vào kho tri thức RAG."),
                    )

    # Upgrade stub seed documents cleanly into structured, embedded Vietnamese HR policies (never touches user docs)
    ensure_rag_phase2_schema(conn)
    ensure_ai_phase3_schema(conn)
    from app.services.ai_rag_service import upgrade_placeholder_seed_documents

    upgrade_placeholder_seed_documents(conn)

    return {
        "roles": len(role_ids),
        "permissions": len(perm_ids),
        "role_permissions_seeded": mapping_count,
    }


def ensure_seed_executive_and_admin_accounts(conn: Any) -> Dict[str, str]:
    """Safely ensure director@company.vn (executive) and admin@company.vn (admin) exist without losing data."""
    result: Dict[str, str] = {}
    targets = [
        ("director@company.vn", "NV079", "USR079", "Trần Minh Quang", "Giám đốc Điều hành", "executive", "0901000079"),
        ("admin@company.vn", "NV080", "USR080", "Nguyễn Hải Đăng", "Quản trị viên Hệ thống", "admin", "0901000080"),
    ]
    pwd_hash = bcrypt.hashpw(DEV_DEFAULT_PASSWORD.encode("utf-8"), bcrypt.gensalt(rounds=4)).decode("utf-8")

    for email, emp_id, user_id, full_name, position, role_code, phone in targets:
        existing_user = conn.execute(
            "SELECT user_id, employee_id FROM users WHERE LOWER(username) = ?",
            (email,),
        ).fetchone()
        if existing_user:
            conn.execute(
                "UPDATE employees SET role = ?, position = ?, manager_id = NULL WHERE employee_id = ?",
                (role_code, position, existing_user["employee_id"]),
            )
            result[email] = f"verified ({existing_user['employee_id']} -> {role_code})"
            continue

        existing_emp = conn.execute(
            "SELECT employee_id FROM employees WHERE employee_id = ?",
            (emp_id,),
        ).fetchone()
        if existing_emp:
            conn.execute(
                """
                UPDATE employees
                SET full_name = ?, position = ?, manager_id = NULL, role = ?, email = ?, phone = ?, employment_status = 'active'
                WHERE employee_id = ?
                """,
                (full_name, position, role_code, email, phone, emp_id),
            )
            linked_user = conn.execute(
                "SELECT user_id FROM users WHERE employee_id = ?",
                (emp_id,),
            ).fetchone()
            if linked_user:
                conn.execute(
                    "UPDATE users SET username = ?, is_active = 1 WHERE user_id = ?",
                    (email, linked_user["user_id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO users (user_id, username, password_hash, employee_id, is_active, must_change_password)
                    VALUES (?, ?, ?, ?, 1, 0)
                    """,
                    (user_id, email, pwd_hash, emp_id),
                )
            result[email] = f"upgraded {emp_id} -> {role_code}"
        else:
            conn.execute(
                """
                INSERT INTO employees (
                    employee_id, full_name, department_id, position, manager_id,
                    start_date, annual_leave_balance, role, employment_status, email, phone
                ) VALUES (?, ?, 'DEPT_OPS', ?, NULL, '2023-01-01', 12.0, ?, 'active', ?, ?)
                """,
                (emp_id, full_name, position, role_code, email, phone),
            )
            conn.execute(
                """
                INSERT INTO users (user_id, username, password_hash, employee_id, is_active, must_change_password)
                VALUES (?, ?, ?, ?, 1, 0)
                """,
                (user_id, email, pwd_hash, emp_id),
            )
            result[email] = f"created {emp_id} -> {role_code}"

    has_exec_leave = conn.execute(
        "SELECT 1 FROM leave_requests WHERE requires_executive_approval = 1 LIMIT 1"
    ).fetchone()
    if not has_exec_leave:
        conn.execute(
            """
            UPDATE leave_requests
            SET requires_executive_approval = 1
            WHERE request_id = (
                SELECT request_id FROM leave_requests
                WHERE employee_id = 'NV068' AND status = 'pending'
                ORDER BY request_id ASC
                LIMIT 1
            )
            """
        )

    return result


def migrate_rbac_5_roles(
    db_path: Optional[Path | str] = None,
    seed_demo_accounts: bool = True,
) -> Dict[str, Any]:
    """Run non-destructive 5-role RBAC migration on either SQLite or configured PostgreSQL (Supabase)."""
    conn = get_connection(db_path=db_path, readonly=False)
    try:
        if is_postgres_connection(conn):
            schema_res = _ensure_postgres_rbac_schema(conn)
        else:
            schema_res = _ensure_sqlite_rbac_schema(conn)

        account_res: Dict[str, str] = {}
        if seed_demo_accounts and os.getenv("APP_ENV", "development").lower() != "production":
            account_res = ensure_seed_executive_and_admin_accounts(conn)

        rbac_res = seed_rbac_and_system_defaults(conn, sync_strict_role_matrix=True)
        conn.commit()
        return {
            "schema": schema_res,
            "accounts": account_res,
            "rbac": rbac_res,
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def migrate_rag_phase2(
    db_path: Optional[Path | str] = None,
    upgrade_placeholders: bool = True,
) -> Dict[str, Any]:
    """Run non-destructive Phase 2 RAG schema migration & idempotent seed doc indexing on SQLite or Supabase PG."""
    conn = get_connection(db_path=db_path, readonly=False)
    try:
        schema_res = ensure_rag_phase2_schema(conn)
        seed_res: Dict[str, Any] = {"upgraded": [], "skipped": []}
        if upgrade_placeholders:
            from app.services.ai_rag_service import upgrade_placeholder_seed_documents

            seed_res = upgrade_placeholder_seed_documents(conn)
        conn.commit()
        return {"schema": schema_res, "documents": seed_res}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def migrate_ai_phase3(db_path: Optional[Path | str] = None) -> Dict[str, Any]:
    """Run non-destructive Phase 3 AI Conversation schema migration on SQLite or Supabase PG."""
    conn = get_connection(db_path=db_path, readonly=False)
    try:
        schema_res = ensure_ai_phase3_schema(conn)
        conn.commit()
        return {"schema": schema_res}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_face_kiosk_schema(conn: Any) -> Dict[str, Any]:
    """Non-destructively align Face Recognition & Separate Kiosk Device Auth schema (SQLite & Supabase PG).

    - Extends `kiosk_devices` with pairing code hash, expiry, activation/deactivation timestamps & device_status.
    - Creates `kiosk_device_sessions` for HttpOnly cookie device sessions (hashed tokens only, NEVER plaintext).
    - Makes `face_scan_logs.kiosk_user_id` nullable so device-authenticated Kiosk scans log cleanly without HR JWT
      while preserving 100% of existing scan history.
    - Ensures `face_profiles`, `face_consent_records`, `face_scan_logs`, `attendance_policies` exist on SQLite.
    - Enables RLS and revokes anon/authenticated grants on Supabase PostgreSQL.
    """
    changes: List[str] = []
    if is_postgres_connection(conn):
        pg_alters = [
            ("kiosk_devices.device_status", "ALTER TABLE public.kiosk_devices ADD COLUMN IF NOT EXISTS device_status TEXT NOT NULL DEFAULT 'pending_activation'"),
            ("kiosk_devices.pairing_code_hash", "ALTER TABLE public.kiosk_devices ADD COLUMN IF NOT EXISTS pairing_code_hash TEXT"),
            ("kiosk_devices.pairing_code_expires_at", "ALTER TABLE public.kiosk_devices ADD COLUMN IF NOT EXISTS pairing_code_expires_at TIMESTAMPTZ"),
            ("kiosk_devices.pairing_code_used_at", "ALTER TABLE public.kiosk_devices ADD COLUMN IF NOT EXISTS pairing_code_used_at TIMESTAMPTZ"),
            ("kiosk_devices.activated_at", "ALTER TABLE public.kiosk_devices ADD COLUMN IF NOT EXISTS activated_at TIMESTAMPTZ"),
            ("kiosk_devices.deactivated_at", "ALTER TABLE public.kiosk_devices ADD COLUMN IF NOT EXISTS deactivated_at TIMESTAMPTZ"),
            ("face_scan_logs.kiosk_user_id_nullable", "ALTER TABLE public.face_scan_logs ALTER COLUMN kiosk_user_id DROP NOT NULL"),
            ("face_scan_logs.attendance_id", "ALTER TABLE public.face_scan_logs ADD COLUMN IF NOT EXISTS attendance_id BIGINT REFERENCES public.attendance(id) ON UPDATE CASCADE ON DELETE SET NULL"),
            ("face_scan_logs.second_best_score", "ALTER TABLE public.face_scan_logs ADD COLUMN IF NOT EXISTS second_best_score DOUBLE PRECISION"),
        ]
        for label, stmt in pg_alters:
            conn.execute(stmt)
            changes.append(f"ensured pg {label}")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS public.kiosk_device_sessions (
                session_id TEXT PRIMARY KEY,
                kiosk_device_id TEXT NOT NULL REFERENCES public.kiosk_devices(kiosk_device_id)
                    ON UPDATE CASCADE ON DELETE CASCADE,
                access_token_hash TEXT NOT NULL UNIQUE,
                refresh_token_hash TEXT NOT NULL UNIQUE,
                expires_at TIMESTAMPTZ NOT NULL,
                refresh_expires_at TIMESTAMPTZ NOT NULL,
                revoked_at TIMESTAMPTZ,
                last_used_at TIMESTAMPTZ,
                client_ip TEXT,
                user_agent TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_kiosk_sessions_device ON public.kiosk_device_sessions(kiosk_device_id, created_at DESC)"
        )
        conn.execute("ALTER TABLE public.kiosk_device_sessions ENABLE ROW LEVEL SECURITY")
        conn.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                    REVOKE ALL ON TABLE public.kiosk_device_sessions FROM anon;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    REVOKE ALL ON TABLE public.kiosk_device_sessions FROM authenticated;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                    GRANT ALL ON TABLE public.kiosk_device_sessions TO service_role;
                    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role;
                END IF;
            END;
            $$
            """
        )
        changes.append("ensured public.kiosk_device_sessions (RLS + least privilege)")
        return {"engine": "postgresql", "changes": changes}

    # SQLite non-destructive alignment
    if _sqlite_table_exists(conn, "kiosk_devices"):
        kd_cols = _sqlite_column_names(conn, "kiosk_devices")
        for col, stmt in [
            ("device_secret_hash", "ALTER TABLE kiosk_devices ADD COLUMN device_secret_hash TEXT NULL"),
            ("device_status", "ALTER TABLE kiosk_devices ADD COLUMN device_status TEXT NOT NULL DEFAULT 'pending_activation'"),
            ("pairing_code_hash", "ALTER TABLE kiosk_devices ADD COLUMN pairing_code_hash TEXT NULL"),
            ("pairing_code_expires_at", "ALTER TABLE kiosk_devices ADD COLUMN pairing_code_expires_at TEXT NULL"),
            ("pairing_code_used_at", "ALTER TABLE kiosk_devices ADD COLUMN pairing_code_used_at TEXT NULL"),
            ("activated_at", "ALTER TABLE kiosk_devices ADD COLUMN activated_at TEXT NULL"),
            ("deactivated_at", "ALTER TABLE kiosk_devices ADD COLUMN deactivated_at TEXT NULL"),
        ]:
            if col not in kd_cols:
                conn.execute(stmt)
                changes.append(f"added kiosk_devices.{col}")

    # The earlier YuNet/SFace prototype used the same table names with a
    # different embedding format. Preserve those encrypted records and logs;
    # they cannot be interpreted as the 512-dimensional InsightFace profiles.
    for table, required_column, archive in (
        ('face_profiles', 'embedding_ciphertext', 'face_profiles_legacy_yunet'),
        ('face_scan_logs', 'created_at', 'face_scan_logs_legacy_yunet'),
    ):
        if _sqlite_table_exists(conn, table) and required_column not in _sqlite_column_names(conn, table):
            if _sqlite_table_exists(conn, archive):
                raise RuntimeError(f'Cannot archive legacy {table}: {archive} already exists')
            conn.execute(f'ALTER TABLE {table} RENAME TO {archive}')
            changes.append(f'archived legacy {table} as {archive}')

    sqlite_ddls = [
        """
        CREATE TABLE IF NOT EXISTS kiosk_device_sessions (
            session_id TEXT PRIMARY KEY,
            kiosk_device_id TEXT NOT NULL,
            access_token_hash TEXT NOT NULL UNIQUE,
            refresh_token_hash TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL,
            refresh_expires_at TEXT NOT NULL,
            revoked_at TEXT NULL,
            last_used_at TEXT NULL,
            client_ip TEXT NULL,
            user_agent TEXT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (kiosk_device_id) REFERENCES kiosk_devices(kiosk_device_id) ON UPDATE CASCADE ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS attendance_policies (
            policy_id INTEGER PRIMARY KEY AUTOINCREMENT,
            policy_name TEXT NOT NULL,
            department_id TEXT NULL,
            timezone_name TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
            work_start TEXT NOT NULL DEFAULT '08:30:00',
            work_end TEXT NOT NULL DEFAULT '17:30:00',
            break_minutes INTEGER NOT NULL DEFAULT 60 CHECK (break_minutes >= 0),
            grace_late_minutes INTEGER NOT NULL DEFAULT 5 CHECK (grace_late_minutes >= 0),
            target_work_hours REAL NOT NULL DEFAULT 8.0 CHECK (target_work_hours > 0),
            effective_from TEXT NOT NULL DEFAULT '2026-01-01',
            effective_to TEXT NULL,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_by_user_id TEXT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (department_id) REFERENCES departments(department_id) ON UPDATE CASCADE ON DELETE RESTRICT,
            FOREIGN KEY (created_by_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS face_consent_records (
            consent_id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id TEXT NOT NULL,
            action TEXT NOT NULL CHECK (action IN ('given', 'withdrawn')),
            purpose TEXT NOT NULL,
            consent_version TEXT NOT NULL DEFAULT 'v1.0',
            notice_snapshot TEXT NOT NULL,
            recorded_by_user_id TEXT NULL,
            recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            withdrawal_reason TEXT NULL,
            evidence_reference TEXT NULL,
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id) ON UPDATE CASCADE ON DELETE RESTRICT,
            FOREIGN KEY (recorded_by_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS face_profiles (
            employee_id TEXT PRIMARY KEY,
            embedding_ciphertext TEXT NOT NULL,
            model_provider TEXT NOT NULL DEFAULT 'insightface',
            model_name TEXT NOT NULL DEFAULT 'buffalo_l',
            model_version TEXT NOT NULL DEFAULT 'v1',
            model_checksum TEXT NULL,
            embedding_dimension INTEGER NOT NULL DEFAULT 512 CHECK (embedding_dimension > 0),
            preprocessing_version TEXT NOT NULL DEFAULT 'v1',
            threshold_version TEXT NOT NULL DEFAULT 'v1',
            consent_given INTEGER NOT NULL DEFAULT 0 CHECK (consent_given IN (0, 1)),
            consent_at TEXT NULL,
            consent_version TEXT NULL,
            latest_consent_id INTEGER NULL,
            enrolled_by_user_id TEXT NOT NULL,
            sample_count INTEGER NOT NULL DEFAULT 3 CHECK (sample_count >= 1),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            enrolled_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            CHECK (consent_given = 0 OR consent_at IS NOT NULL),
            CHECK (is_active = 0 OR consent_given = 1),
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id) ON UPDATE CASCADE ON DELETE RESTRICT,
            FOREIGN KEY (latest_consent_id) REFERENCES face_consent_records(consent_id) ON UPDATE CASCADE ON DELETE SET NULL,
            FOREIGN KEY (enrolled_by_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE RESTRICT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS face_scan_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kiosk_user_id TEXT NULL,
            kiosk_device_id TEXT NULL,
            employee_id TEXT NULL,
            attendance_id INTEGER NULL,
            similarity_score REAL NULL,
            second_best_score REAL NULL,
            liveness_status TEXT NOT NULL DEFAULT 'not_checked' CHECK (liveness_status IN ('live', 'spoof', 'input_rejected', 'not_checked', 'error')),
            liveness_score REAL NULL,
            model_name TEXT NOT NULL DEFAULT 'buffalo_l',
            model_version TEXT NOT NULL DEFAULT 'v1',
            action TEXT NOT NULL CHECK (action IN ('check_in', 'check_out', 'none')),
            result TEXT NOT NULL CHECK (result IN ('success', 'unrecognized', 'ambiguous', 'duplicate', 'blocked', 'liveness_failed', 'input_rejected', 'error')),
            failure_code TEXT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (kiosk_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL,
            FOREIGN KEY (kiosk_device_id) REFERENCES kiosk_devices(kiosk_device_id) ON UPDATE CASCADE ON DELETE SET NULL,
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id) ON UPDATE CASCADE ON DELETE SET NULL,
            FOREIGN KEY (attendance_id) REFERENCES attendance(id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """,
    ]
    for stmt in sqlite_ddls:
        conn.execute(stmt)

    if _sqlite_table_exists(conn, "face_scan_logs"):
        fsl_cols = _sqlite_column_names(conn, "face_scan_logs")
        if "attendance_id" not in fsl_cols:
            conn.execute("ALTER TABLE face_scan_logs ADD COLUMN attendance_id INTEGER NULL")
            changes.append("added face_scan_logs.attendance_id")
        if "second_best_score" not in fsl_cols:
            conn.execute("ALTER TABLE face_scan_logs ADD COLUMN second_best_score REAL NULL")
            changes.append("added face_scan_logs.second_best_score")

    conn.execute("CREATE INDEX IF NOT EXISTS idx_kiosk_sessions_device ON kiosk_device_sessions(kiosk_device_id, created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_face_profiles_active ON face_profiles(is_active, consent_given)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_face_scan_logs_created ON face_scan_logs(created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_face_scan_logs_device ON face_scan_logs(kiosk_device_id, created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_face_scan_logs_employee ON face_scan_logs(employee_id, created_at DESC)")

    # Ensure default global attendance policy exists on SQLite
    has_pol = conn.execute(
        "SELECT 1 FROM attendance_policies WHERE department_id IS NULL AND is_active = 1 LIMIT 1"
    ).fetchone()
    if not has_pol:
        conn.execute(
            """
            INSERT INTO attendance_policies (
                policy_name, department_id, timezone_name, work_start, work_end,
                break_minutes, grace_late_minutes, target_work_hours, effective_from, is_active
            ) VALUES ('Chính sách chấm công chuẩn công ty', NULL, 'Asia/Ho_Chi_Minh', '08:30:00', '17:30:00', 60, 5, 8.0, '2026-01-01', 1)
            """
        )
        changes.append("seeded default sqlite attendance_policy")

    changes.append("ensured sqlite face & kiosk device tables/indexes")
    return {"engine": "sqlite", "changes": changes}


def migrate_face_kiosk_schema(db_path: Optional[Path | str] = None) -> Dict[str, Any]:
    """Run non-destructive Face Recognition & Kiosk Device Auth migration on SQLite or Supabase PG."""
    conn = get_connection(db_path=db_path, readonly=False)
    try:
        schema_res = ensure_face_kiosk_schema(conn)
        # Idempotently insert any new default kiosk settings without overwriting existing HR/Admin values
        pg = is_postgres_connection(conn)
        seeded_settings = 0
        for key, cat, val, vtype, desc in DEFAULT_SYSTEM_SETTINGS:
            if cat != "kiosk":
                continue
            if pg:
                conn.execute(
                    """
                    INSERT INTO public.system_settings (setting_key, category, setting_value, value_type, description)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (setting_key) DO NOTHING
                    """,
                    (key, cat, val, vtype, desc),
                )
            else:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO system_settings (setting_key, category, setting_value, value_type, description)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (key, cat, val, vtype, desc),
                )
            seeded_settings += 1
        conn.commit()
        return {"schema": schema_res, "kiosk_settings_checked": seeded_settings}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def migrate_notifications_sprint3(db_path: Optional[Path | str] = None) -> Dict[str, Any]:
    """Run non-destructive Sprint 3 Notification Center migration (missing column, indexes, owner-only RLS)."""
    conn = get_connection(db_path=db_path, readonly=False)
    try:
        schema_res = ensure_notifications_schema(conn)
        conn.commit()
        return {"schema": schema_res}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_supabase_auth_schema(conn: Any) -> Dict[str, Any]:
    """Idempotently align `public.users` and `public.account_invitations` for Supabase Auth + Hybrid Migration.

    Guarantees:
    - Non-destructive: NEVER drops, truncates, or overwrites existing `public.users`, `employees`, `user_roles`,
      `attendance`, `leave_requests`, or bcrypt `password_hash` values.
    - Makes `password_hash` nullable so newly invited Supabase Auth users never store fake/default local passwords.
    - Enforces 1:1 UNIQUE `auth_user_id` with `REFERENCES auth.users(id) ON DELETE SET NULL`.
    - Creates `public.account_invitations` metadata table with RLS enabled and zero anon/authenticated exposure.
    """
    changes: List[str] = []

    if is_postgres_connection(conn):
        conn.execute("ALTER TABLE public.users ALTER COLUMN password_hash DROP NOT NULL")
        changes.append("made public.users.password_hash nullable")

        for col_sql in [
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS auth_user_id UUID NULL",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS auth_status VARCHAR(32) NOT NULL DEFAULT 'legacy'",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS invited_at TIMESTAMPTZ NULL",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS invite_expires_at TIMESTAMPTZ NULL",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS activated_at TIMESTAMPTZ NULL",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS auth_last_error TEXT NULL",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS legacy_login_disabled_at TIMESTAMPTZ NULL",
        ]:
            conn.execute(col_sql)
        changes.append("ensured Supabase Auth columns on public.users")

        conn.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'users_auth_user_id_key'
                ) THEN
                    ALTER TABLE public.users ADD CONSTRAINT users_auth_user_id_key UNIQUE (auth_user_id);
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'users_auth_status_check'
                ) THEN
                    ALTER TABLE public.users ADD CONSTRAINT users_auth_status_check CHECK (
                        auth_status IN ('legacy', 'invitation_pending', 'invite_failed', 'invite_expired', 'active', 'disabled')
                    );
                END IF;

                IF EXISTS (
                    SELECT 1 FROM information_schema.tables
                    WHERE table_schema = 'auth' AND table_name = 'users'
                ) AND NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'users_auth_user_id_fkey'
                ) THEN
                    ALTER TABLE public.users
                        ADD CONSTRAINT users_auth_user_id_fkey
                        FOREIGN KEY (auth_user_id) REFERENCES auth.users(id) ON DELETE SET NULL;
                END IF;
            END;
            $$
            """
        )
        changes.append("ensured UNIQUE, CHECK, and auth.users(id) ON DELETE SET NULL FK on public.users")

        conn.execute(
            """
            UPDATE public.users
            SET auth_status = 'disabled'
            WHERE is_active = 0 AND auth_status = 'legacy'
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS public.account_invitations (
                invitation_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES public.users(user_id)
                    ON UPDATE CASCADE ON DELETE CASCADE,
                auth_user_id UUID NULL REFERENCES auth.users(id) ON DELETE SET NULL,
                email TEXT NOT NULL,
                invitation_status VARCHAR(32) NOT NULL DEFAULT 'pending' CHECK (
                    invitation_status IN ('pending', 'accepted', 'expired', 'failed', 'revoked')
                ),
                invited_by TEXT NULL REFERENCES public.users(user_id)
                    ON UPDATE CASCADE ON DELETE SET NULL,
                sent_at TIMESTAMPTZ NULL,
                expires_at TIMESTAMPTZ NULL,
                accepted_at TIMESTAMPTZ NULL,
                revoked_at TIMESTAMPTZ NULL,
                resend_count INTEGER NOT NULL DEFAULT 0 CHECK (resend_count >= 0),
                last_error TEXT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_users_auth_status ON public.users(auth_status)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_auth_user_id_not_null ON public.users(auth_user_id) WHERE auth_user_id IS NOT NULL"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_account_invitations_user ON public.account_invitations(user_id, created_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_account_invitations_status ON public.account_invitations(invitation_status, expires_at)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_account_invitations_email_lower ON public.account_invitations(LOWER(email))"
        )

        # Attach updated_at trigger & strict server-only RLS on account_invitations
        conn.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM pg_proc p
                    JOIN pg_namespace n ON n.oid = p.pronamespace
                    WHERE n.nspname = 'public' AND p.proname = 'set_updated_at'
                ) AND NOT EXISTS (
                    SELECT 1 FROM pg_trigger WHERE tgname = 'trg_account_invitations_updated_at'
                ) THEN
                    CREATE TRIGGER trg_account_invitations_updated_at
                        BEFORE UPDATE ON public.account_invitations
                        FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
                END IF;
            END;
            $$
            """
        )
        conn.execute("ALTER TABLE public.account_invitations ENABLE ROW LEVEL SECURITY")
        conn.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                    REVOKE ALL ON TABLE public.account_invitations FROM anon;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    REVOKE ALL ON TABLE public.account_invitations FROM authenticated;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                    GRANT ALL ON TABLE public.account_invitations TO service_role;
                    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role;
                END IF;
            END;
            $$
            """
        )
        changes.append("ensured public.account_invitations with indexes & RLS")
        return {"engine": "postgresql", "changes": changes}

    # SQLite non-destructive alignment
    if _sqlite_table_exists(conn, "users"):
        u_sql = _sqlite_table_sql(conn, "users")
        u_cols = _sqlite_column_names(conn, "users")
        needs_users_rebuild = (
            "password_hash TEXT NOT NULL" in u_sql
            or "_employees_legacy_3role" in u_sql
        )
        if needs_users_rebuild:
            conn.commit()
            conn.execute("PRAGMA foreign_keys = OFF;")
            conn.execute("PRAGMA legacy_alter_table = ON;")
            conn.execute("ALTER TABLE users RENAME TO _users_legacy_supabase_mig;")
            conn.execute(
                """
                CREATE TABLE users (
                    user_id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NULL,
                    employee_id TEXT NOT NULL UNIQUE,
                    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                    last_login_at TEXT NULL,
                    must_change_password INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0, 1)),
                    auth_user_id TEXT NULL UNIQUE,
                    auth_status TEXT NOT NULL DEFAULT 'legacy' CHECK (
                        auth_status IN ('legacy', 'invitation_pending', 'invite_failed', 'invite_expired', 'active', 'disabled')
                    ),
                    invited_at TEXT NULL,
                    invite_expires_at TEXT NULL,
                    activated_at TEXT NULL,
                    auth_last_error TEXT NULL,
                    legacy_login_disabled_at TEXT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
                    FOREIGN KEY (employee_id) REFERENCES employees(employee_id) ON UPDATE CASCADE ON DELETE RESTRICT
                )
                """
            )
            sel_auth_uid = "auth_user_id" if "auth_user_id" in u_cols else "NULL"
            sel_auth_st = "auth_status" if "auth_status" in u_cols else "'legacy'"
            sel_inv_at = "invited_at" if "invited_at" in u_cols else "NULL"
            sel_inv_exp = "invite_expires_at" if "invite_expires_at" in u_cols else "NULL"
            sel_act_at = "activated_at" if "activated_at" in u_cols else "NULL"
            sel_last_err = "auth_last_error" if "auth_last_error" in u_cols else "NULL"
            sel_leg_dis = "legacy_login_disabled_at" if "legacy_login_disabled_at" in u_cols else "NULL"
            sel_must_chg = "must_change_password" if "must_change_password" in u_cols else "0"
            sel_last_log = "last_login_at" if "last_login_at" in u_cols else "NULL"
            sel_created = "created_at" if "created_at" in u_cols else "strftime('%Y-%m-%d %H:%M:%S', 'now')"
            conn.execute(
                f"""
                INSERT INTO users (
                    user_id, username, password_hash, employee_id, is_active, last_login_at,
                    must_change_password, auth_user_id, auth_status, invited_at, invite_expires_at,
                    activated_at, auth_last_error, legacy_login_disabled_at, created_at
                )
                SELECT
                    user_id, username, password_hash, employee_id, is_active, {sel_last_log},
                    {sel_must_chg}, {sel_auth_uid}, {sel_auth_st}, {sel_inv_at}, {sel_inv_exp},
                    {sel_act_at}, {sel_last_err}, {sel_leg_dis}, {sel_created}
                FROM _users_legacy_supabase_mig
                """
            )
            conn.execute("DROP TABLE _users_legacy_supabase_mig;")
            conn.commit()
            conn.execute("PRAGMA legacy_alter_table = OFF;")
            conn.execute("PRAGMA foreign_keys = ON;")
            changes.append("rebuilt sqlite users table with nullable password_hash & Supabase Auth columns (preserving all rows)")
        else:
            for col, stmt in [
                ("auth_user_id", "ALTER TABLE users ADD COLUMN auth_user_id TEXT NULL"),
                ("auth_status", "ALTER TABLE users ADD COLUMN auth_status TEXT NOT NULL DEFAULT 'legacy'"),
                ("invited_at", "ALTER TABLE users ADD COLUMN invited_at TEXT NULL"),
                ("invite_expires_at", "ALTER TABLE users ADD COLUMN invite_expires_at TEXT NULL"),
                ("activated_at", "ALTER TABLE users ADD COLUMN activated_at TEXT NULL"),
                ("auth_last_error", "ALTER TABLE users ADD COLUMN auth_last_error TEXT NULL"),
                ("legacy_login_disabled_at", "ALTER TABLE users ADD COLUMN legacy_login_disabled_at TEXT NULL"),
            ]:
                if col not in u_cols:
                    conn.execute(stmt)
                    changes.append(f"added users.{col}")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_auth_user_id_not_null ON users(auth_user_id) WHERE auth_user_id IS NOT NULL"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_users_auth_status ON users(auth_status)")
        conn.execute("UPDATE users SET auth_status = 'disabled' WHERE is_active = 0 AND auth_status = 'legacy'")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS account_invitations (
            invitation_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            auth_user_id TEXT NULL,
            email TEXT NOT NULL,
            invitation_status TEXT NOT NULL DEFAULT 'pending' CHECK (
                invitation_status IN ('pending', 'accepted', 'expired', 'failed', 'revoked')
            ),
            invited_by TEXT NULL,
            sent_at TEXT NULL,
            expires_at TEXT NULL,
            accepted_at TEXT NULL,
            revoked_at TEXT NULL,
            resend_count INTEGER NOT NULL DEFAULT 0 CHECK (resend_count >= 0),
            last_error TEXT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE CASCADE,
            FOREIGN KEY (invited_by) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_account_invitations_user ON account_invitations(user_id, created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_account_invitations_status ON account_invitations(invitation_status, expires_at)")
    changes.append("ensured sqlite users auth columns and account_invitations table")
    return {"engine": "sqlite", "changes": changes}


def ensure_attendance_evidence_schema(conn: Any) -> Dict[str, Any]:
    """Non-destructively create Attendance Evidence & Review (Phase 1) tables & indexes (SQLite & Supabase PG).

    - Zero modifications to existing `attendance` or `anomalies` constraints/data.
    - Enables RLS & revokes anon/authenticated on Supabase PostgreSQL.
    """
    changes: List[str] = []
    if is_postgres_connection(conn):
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS public.attendance_evidence (
                evidence_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                attendance_id BIGINT NOT NULL REFERENCES public.attendance(id)
                    ON UPDATE CASCADE ON DELETE RESTRICT,
                employee_id TEXT NOT NULL REFERENCES public.employees(employee_id)
                    ON UPDATE CASCADE ON DELETE RESTRICT,
                event_type TEXT NOT NULL CHECK (event_type IN ('check_in', 'check_out')),
                evidence_type TEXT NOT NULL DEFAULT 'face_snapshot'
                    CHECK (evidence_type IN ('face_snapshot', 'liveness_keyframe', 'manual_verification')),
                storage_bucket TEXT NOT NULL DEFAULT 'attendance-evidence',
                storage_object_path TEXT NULL,
                mime_type TEXT NULL,
                file_size_bytes INTEGER NULL CHECK (file_size_bytes IS NULL OR file_size_bytes >= 0),
                sha256_checksum TEXT NULL,
                trigger_reason TEXT NOT NULL DEFAULT 'policy_required',
                upload_status TEXT NOT NULL DEFAULT 'uploaded'
                    CHECK (upload_status IN ('uploaded', 'failed', 'expired', 'deleted')),
                upload_error TEXT NULL,
                consent_verified BOOLEAN NOT NULL DEFAULT TRUE,
                captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                expires_at TIMESTAMPTZ NOT NULL,
                deleted_at TIMESTAMPTZ NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS public.anomaly_review_states (
                anomaly_id BIGINT PRIMARY KEY REFERENCES public.anomalies(anomaly_id)
                    ON UPDATE CASCADE ON DELETE CASCADE,
                attendance_id BIGINT NULL REFERENCES public.attendance(id)
                    ON UPDATE CASCADE ON DELETE SET NULL,
                workflow_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
                    CHECK (workflow_status IN (
                        'PENDING_REVIEW',
                        'IN_REVIEW',
                        'WAITING_EMPLOYEE',
                        'RESOLVED_VALID',
                        'RESOLVED_INVALID',
                        'NEEDS_FOLLOW_UP'
                    )),
                assigned_reviewer_user_id TEXT NULL REFERENCES public.users(user_id)
                    ON UPDATE CASCADE ON DELETE SET NULL,
                conclusion_reason TEXT NULL,
                internal_note TEXT NULL,
                explanation_requested_at TIMESTAMPTZ NULL,
                explanation_requested_by TEXT NULL REFERENCES public.users(user_id)
                    ON UPDATE CASCADE ON DELETE SET NULL,
                explanation_request_note TEXT NULL,
                employee_explanation TEXT NULL,
                employee_explained_at TIMESTAMPTZ NULL,
                updated_by_user_id TEXT NULL REFERENCES public.users(user_id)
                    ON UPDATE CASCADE ON DELETE SET NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS public.attendance_review_audit_logs (
                audit_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                actor_user_id TEXT NOT NULL REFERENCES public.users(user_id)
                    ON UPDATE CASCADE ON DELETE RESTRICT,
                actor_role TEXT NOT NULL,
                action TEXT NOT NULL,
                anomaly_id BIGINT NULL REFERENCES public.anomalies(anomaly_id)
                    ON UPDATE CASCADE ON DELETE SET NULL,
                attendance_id BIGINT NULL REFERENCES public.attendance(id)
                    ON UPDATE CASCADE ON DELETE SET NULL,
                evidence_id BIGINT NULL REFERENCES public.attendance_evidence(evidence_id)
                    ON UPDATE CASCADE ON DELETE SET NULL,
                previous_status TEXT NULL,
                new_status TEXT NULL,
                note TEXT NULL,
                metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                ip_address TEXT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_attendance_evidence_att ON public.attendance_evidence(attendance_id, created_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_attendance_evidence_emp ON public.attendance_evidence(employee_id, captured_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_attendance_evidence_retention ON public.attendance_evidence(upload_status, expires_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_anomaly_review_states_status ON public.anomaly_review_states(workflow_status, updated_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_anomaly_review_states_reviewer ON public.anomaly_review_states(assigned_reviewer_user_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_att_review_audit_created ON public.attendance_review_audit_logs(created_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_att_review_audit_anomaly ON public.attendance_review_audit_logs(anomaly_id, created_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_att_review_audit_attendance ON public.attendance_review_audit_logs(attendance_id, created_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_att_review_audit_evidence ON public.attendance_review_audit_logs(evidence_id, created_at DESC)")
        conn.execute("ALTER TABLE public.attendance_evidence ENABLE ROW LEVEL SECURITY")
        conn.execute("ALTER TABLE public.anomaly_review_states ENABLE ROW LEVEL SECURITY")
        conn.execute("ALTER TABLE public.attendance_review_audit_logs ENABLE ROW LEVEL SECURITY")
        conn.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                    REVOKE ALL ON TABLE
                        public.attendance_evidence,
                        public.anomaly_review_states,
                        public.attendance_review_audit_logs
                    FROM anon;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    REVOKE ALL ON TABLE
                        public.attendance_evidence,
                        public.anomaly_review_states,
                        public.attendance_review_audit_logs
                    FROM authenticated;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                    GRANT ALL ON TABLE
                        public.attendance_evidence,
                        public.anomaly_review_states,
                        public.attendance_review_audit_logs
                    TO service_role;
                    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role;
                END IF;
            END;
            $$
            """
        )
        changes.append("ensured public.attendance_evidence, anomaly_review_states & attendance_review_audit_logs (RLS + least privilege)")
        return {"engine": "postgresql", "changes": changes}

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attendance_evidence (
            evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
            attendance_id INTEGER NOT NULL,
            employee_id TEXT NOT NULL,
            event_type TEXT NOT NULL CHECK (event_type IN ('check_in', 'check_out')),
            evidence_type TEXT NOT NULL DEFAULT 'face_snapshot' CHECK (evidence_type IN ('face_snapshot', 'liveness_keyframe', 'manual_verification')),
            storage_bucket TEXT NOT NULL DEFAULT 'attendance-evidence',
            storage_object_path TEXT NULL,
            mime_type TEXT NULL,
            file_size_bytes INTEGER NULL CHECK (file_size_bytes IS NULL OR file_size_bytes >= 0),
            sha256_checksum TEXT NULL,
            trigger_reason TEXT NOT NULL DEFAULT 'policy_required',
            upload_status TEXT NOT NULL DEFAULT 'uploaded' CHECK (upload_status IN ('uploaded', 'failed', 'expired', 'deleted')),
            upload_error TEXT NULL,
            consent_verified INTEGER NOT NULL DEFAULT 1 CHECK (consent_verified IN (0, 1)),
            captured_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            expires_at TEXT NOT NULL,
            deleted_at TEXT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (attendance_id) REFERENCES attendance(id) ON UPDATE CASCADE ON DELETE RESTRICT,
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id) ON UPDATE CASCADE ON DELETE RESTRICT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS anomaly_review_states (
            anomaly_id INTEGER PRIMARY KEY,
            attendance_id INTEGER NULL,
            workflow_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW' CHECK (
                workflow_status IN (
                    'PENDING_REVIEW',
                    'IN_REVIEW',
                    'WAITING_EMPLOYEE',
                    'RESOLVED_VALID',
                    'RESOLVED_INVALID',
                    'NEEDS_FOLLOW_UP'
                )
            ),
            assigned_reviewer_user_id TEXT NULL,
            conclusion_reason TEXT NULL,
            internal_note TEXT NULL,
            explanation_requested_at TEXT NULL,
            explanation_requested_by TEXT NULL,
            explanation_request_note TEXT NULL,
            employee_explanation TEXT NULL,
            employee_explained_at TEXT NULL,
            updated_by_user_id TEXT NULL,
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (anomaly_id) REFERENCES anomalies(anomaly_id) ON UPDATE CASCADE ON DELETE CASCADE,
            FOREIGN KEY (attendance_id) REFERENCES attendance(id) ON UPDATE CASCADE ON DELETE SET NULL,
            FOREIGN KEY (assigned_reviewer_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL,
            FOREIGN KEY (explanation_requested_by) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL,
            FOREIGN KEY (updated_by_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attendance_review_audit_logs (
            audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_user_id TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            action TEXT NOT NULL,
            anomaly_id INTEGER NULL,
            attendance_id INTEGER NULL,
            evidence_id INTEGER NULL,
            previous_status TEXT NULL,
            new_status TEXT NULL,
            note TEXT NULL,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            ip_address TEXT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
            FOREIGN KEY (actor_user_id) REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE RESTRICT,
            FOREIGN KEY (anomaly_id) REFERENCES anomalies(anomaly_id) ON UPDATE CASCADE ON DELETE SET NULL,
            FOREIGN KEY (attendance_id) REFERENCES attendance(id) ON UPDATE CASCADE ON DELETE SET NULL,
            FOREIGN KEY (evidence_id) REFERENCES attendance_evidence(evidence_id) ON UPDATE CASCADE ON DELETE SET NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_attendance_evidence_att ON attendance_evidence(attendance_id, created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_attendance_evidence_emp ON attendance_evidence(employee_id, captured_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_attendance_evidence_retention ON attendance_evidence(upload_status, expires_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_anomaly_review_states_status ON anomaly_review_states(workflow_status, updated_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_att_review_audit_created ON attendance_review_audit_logs(created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_att_review_audit_anomaly ON attendance_review_audit_logs(anomaly_id, created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_att_review_audit_evidence ON attendance_review_audit_logs(evidence_id, created_at DESC)")
    changes.append("ensured sqlite attendance_evidence, anomaly_review_states & attendance_review_audit_logs")
    return {"engine": "sqlite", "changes": changes}


def ensure_hourly_leave_schema(conn: Any) -> Dict[str, Any]:
    """Non-destructively align `leave_requests`, `v_leave_requests`, and `v_attendance_daily` for Hourly Leave.

    - Zero modifications to existing full-day leave requests or attendance records.
    - Existing rows automatically retain `leave_unit = 'full_day'`.
    - Idempotent on both Supabase PostgreSQL and SQLite.
    """
    changes: List[str] = []
    if is_postgres_connection(conn):
        conn.execute(
            """
            ALTER TABLE public.leave_requests
                ADD COLUMN IF NOT EXISTS leave_unit TEXT NOT NULL DEFAULT 'full_day',
                ADD COLUMN IF NOT EXISTS start_time TEXT NULL,
                ADD COLUMN IF NOT EXISTS end_time TEXT NULL,
                ADD COLUMN IF NOT EXISTS leave_hours NUMERIC(5, 2) NULL,
                ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            """
        )
        conn.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'leave_requests_leave_unit_check'
                ) THEN
                    ALTER TABLE public.leave_requests
                        ADD CONSTRAINT leave_requests_leave_unit_check
                        CHECK (leave_unit IN ('full_day', 'hourly'));
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'leave_requests_hourly_fields_check'
                ) THEN
                    ALTER TABLE public.leave_requests
                        ADD CONSTRAINT leave_requests_hourly_fields_check
                        CHECK (
                            (leave_unit = 'full_day' AND start_time IS NULL AND end_time IS NULL AND leave_hours IS NULL)
                            OR
                            (
                                leave_unit = 'hourly'
                                AND from_date = to_date
                                AND start_time IS NOT NULL
                                AND end_time IS NOT NULL
                                AND start_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                                AND end_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                                AND end_time > start_time
                                AND leave_hours IS NOT NULL
                                AND leave_hours > 0
                                AND leave_hours <= 8.0
                            )
                        );
                END IF;

                IF EXISTS (
                    SELECT 1 FROM pg_proc p
                    JOIN pg_namespace n ON n.oid = p.pronamespace
                    WHERE n.nspname = 'public' AND p.proname = 'set_updated_at' AND p.prokind = 'f'
                ) AND NOT EXISTS (
                    SELECT 1 FROM pg_trigger WHERE tgname = 'trg_leave_requests_updated_at'
                ) THEN
                    CREATE TRIGGER trg_leave_requests_updated_at
                        BEFORE UPDATE ON public.leave_requests
                        FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
                END IF;
            END;
            $$
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_leave_requests_emp_unit_status_dates
                ON public.leave_requests (employee_id, leave_unit, status, from_date, to_date)
            """
        )

        # Check whether v_leave_requests already has the upgraded schema (NUMERIC leave_days + leave_hours)
        has_upgraded_view = conn.execute(
            """
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'v_leave_requests'
              AND column_name = 'leave_hours'
            """
        ).fetchone()
        if not has_upgraded_view:
            conn.execute("DROP VIEW IF EXISTS public.v_leave_requests")
            changes.append("dropped legacy public.v_leave_requests before atomic upgrade")

        conn.execute(
            """
            CREATE OR REPLACE VIEW public.v_leave_requests
            WITH (security_invoker = true) AS
            SELECT
                lr.request_id,
                lr.employee_id,
                e.full_name,
                e.department_id,
                d.name AS department_name,
                lr.leave_type,
                lr.from_date,
                lr.to_date,
                TO_CHAR(lr.from_date, 'YYYY-MM') AS period,
                CASE
                    WHEN lr.leave_unit = 'hourly' AND lr.leave_hours IS NOT NULL
                        THEN ROUND(lr.leave_hours / 8.0, 4)
                    ELSE ((lr.to_date - lr.from_date) + 1)::NUMERIC(8, 4)
                END AS leave_days,
                lr.reason,
                lr.status,
                lr.reviewed_by,
                reviewer.full_name AS reviewer_name,
                lr.reviewed_at,
                lr.decision_note,
                lr.created_at,
                lr.requires_executive_approval,
                lr.leave_unit,
                lr.start_time,
                lr.end_time,
                lr.leave_hours,
                lr.updated_at
            FROM public.leave_requests lr
            JOIN public.employees e ON e.employee_id = lr.employee_id
            JOIN public.departments d ON d.department_id = e.department_id
            LEFT JOIN public.employees reviewer ON reviewer.employee_id = lr.reviewed_by
            """
        )
        conn.execute(
            """
            CREATE OR REPLACE VIEW public.v_attendance_daily
            WITH (security_invoker = true) AS
            SELECT
                a.id,
                a.employee_id,
                e.full_name,
                e.department_id,
                d.name AS department_name,
                a.work_date,
                TO_CHAR(a.work_date, 'YYYY-MM') AS period,
                a.check_in,
                a.check_out,
                a.status,
                a.source,
                CASE
                    WHEN a.status = 'present'
                     AND a.check_in IS NOT NULL
                     AND (EXTRACT(EPOCH FROM (a.check_in - (a.work_date::timestamp + GREATEST(
                             COALESCE(pol.work_start, TIME '08:30'),
                             COALESCE(hl_start.effective_start, COALESCE(pol.work_start, TIME '08:30'))
                         ))))::numeric / 60.0)
                         > COALESCE(pol.grace_late_minutes, 5)
                    THEN ROUND(
                        EXTRACT(EPOCH FROM (a.check_in - (a.work_date::timestamp + GREATEST(
                            COALESCE(pol.work_start, TIME '08:30'),
                            COALESCE(hl_start.effective_start, COALESCE(pol.work_start, TIME '08:30'))
                        ))))::numeric / 60.0
                    )::INTEGER
                    ELSE 0
                END AS late_minutes,
                CASE
                    WHEN a.status = 'present'
                     AND a.check_in IS NOT NULL
                     AND (EXTRACT(EPOCH FROM (a.check_in - (a.work_date::timestamp + GREATEST(
                             COALESCE(pol.work_start, TIME '08:30'),
                             COALESCE(hl_start.effective_start, COALESCE(pol.work_start, TIME '08:30'))
                         ))))::numeric / 60.0)
                         > COALESCE(pol.grace_late_minutes, 5)
                    THEN 1 ELSE 0
                END AS is_late,
                CASE
                    WHEN a.status = 'present' AND a.check_in IS NOT NULL AND a.check_out IS NOT NULL
                    THEN ROUND(GREATEST(
                        0.0::numeric,
                        (EXTRACT(EPOCH FROM (a.check_out - a.check_in))::numeric / 3600.0)
                        - CASE
                            WHEN (EXTRACT(EPOCH FROM (a.check_out - a.check_in))::numeric / 3600.0) > 5.0
                            THEN (COALESCE(pol.break_minutes, 60)::numeric / 60.0)
                            ELSE 0.0::numeric
                          END
                        - COALESCE(hl_overlap.overlap_leave_hours, 0.0::numeric)
                    ), 2)
                    ELSE 0.0::numeric
                END AS work_hours,
                CASE WHEN EXTRACT(ISODOW FROM a.work_date) IN (6, 7) THEN 1 ELSE 0 END AS is_weekend,
                CASE WHEN h.holiday_date IS NOT NULL THEN 1 ELSE 0 END AS is_holiday
            FROM public.attendance a
            JOIN public.employees e ON e.employee_id = a.employee_id
            JOIN public.departments d ON d.department_id = e.department_id
            LEFT JOIN public.holidays h ON h.holiday_date = a.work_date
            LEFT JOIN LATERAL (
                SELECT
                    ap.work_start,
                    ap.grace_late_minutes,
                    ap.break_minutes
                FROM public.attendance_policies ap
                WHERE ap.is_active = TRUE
                  AND (ap.department_id = e.department_id OR ap.department_id IS NULL)
                  AND ap.effective_from <= a.work_date
                  AND (ap.effective_to IS NULL OR ap.effective_to >= a.work_date)
                ORDER BY (ap.department_id IS NOT NULL) DESC, ap.effective_from DESC, ap.policy_id DESC
                LIMIT 1
            ) pol ON TRUE
            LEFT JOIN LATERAL (
                SELECT CASE
                    WHEN MAX(lr.end_time::time) >= TIME '12:00' AND MAX(lr.end_time::time) < TIME '13:00'
                        THEN TIME '13:00'
                    ELSE MAX(lr.end_time::time)
                END AS effective_start
                FROM public.leave_requests lr
                WHERE lr.employee_id = a.employee_id
                  AND lr.status = 'approved'
                  AND lr.leave_unit = 'hourly'
                  AND lr.from_date = a.work_date
                  AND lr.start_time IS NOT NULL
                  AND lr.end_time IS NOT NULL
                  AND lr.start_time::time <= COALESCE(pol.work_start, TIME '08:30')
            ) hl_start ON TRUE
            LEFT JOIN LATERAL (
                SELECT COALESCE(SUM(
                    GREATEST(
                        0.0::numeric,
                        (
                            EXTRACT(EPOCH FROM (
                                LEAST(a.check_out, a.work_date::timestamp + lr.end_time::time)
                                - GREATEST(a.check_in, a.work_date::timestamp + lr.start_time::time)
                            ))::numeric
                            - CASE
                                WHEN (EXTRACT(EPOCH FROM (a.check_out - a.check_in))::numeric / 3600.0) > 5.0
                                THEN GREATEST(
                                    0.0::numeric,
                                    EXTRACT(EPOCH FROM (
                                        LEAST(
                                            LEAST(a.check_out, a.work_date::timestamp + lr.end_time::time),
                                            a.work_date::timestamp + TIME '13:00'
                                        )
                                        - GREATEST(
                                            GREATEST(a.check_in, a.work_date::timestamp + lr.start_time::time),
                                            a.work_date::timestamp + TIME '12:00'
                                        )
                                    ))::numeric
                                )
                                ELSE 0.0::numeric
                              END
                        ) / 3600.0
                    )
                ), 0.0::numeric) AS overlap_leave_hours
                FROM public.leave_requests lr
                WHERE lr.employee_id = a.employee_id
                  AND lr.status = 'approved'
                  AND lr.leave_unit = 'hourly'
                  AND lr.from_date = a.work_date
                  AND lr.start_time IS NOT NULL
                  AND lr.end_time IS NOT NULL
                  AND a.check_in IS NOT NULL
                  AND a.check_out IS NOT NULL
            ) hl_overlap ON TRUE
            """
        )
        conn.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                    REVOKE ALL ON public.v_leave_requests, public.v_attendance_daily FROM anon;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    REVOKE ALL ON public.v_leave_requests, public.v_attendance_daily FROM authenticated;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                    GRANT SELECT ON public.v_leave_requests, public.v_attendance_daily TO service_role;
                END IF;
            END;
            $$
            """
        )
        changes.append("ensured public.leave_requests hourly columns, v_leave_requests & v_attendance_daily")
        return {"engine": "postgresql", "changes": changes}

    # SQLite non-destructive alignment
    if _sqlite_table_exists(conn, "leave_requests"):
        lr_cols = _sqlite_column_names(conn, "leave_requests")
        for col, stmt in [
            ("leave_unit", "ALTER TABLE leave_requests ADD COLUMN leave_unit TEXT NOT NULL DEFAULT 'full_day'"),
            ("start_time", "ALTER TABLE leave_requests ADD COLUMN start_time TEXT NULL"),
            ("end_time", "ALTER TABLE leave_requests ADD COLUMN end_time TEXT NULL"),
            ("leave_hours", "ALTER TABLE leave_requests ADD COLUMN leave_hours REAL NULL"),
            ("updated_at", "ALTER TABLE leave_requests ADD COLUMN updated_at TEXT NULL"),
        ]:
            if col not in lr_cols:
                conn.execute(stmt)
                if col == "updated_at":
                    conn.execute("UPDATE leave_requests SET updated_at = strftime('%Y-%m-%d %H:%M:%S', 'now') WHERE updated_at IS NULL")
                changes.append(f"added leave_requests.{col}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_leave_requests_emp_unit_status_dates ON leave_requests(employee_id, leave_unit, status, from_date, to_date)"
        )
        conn.execute("DROP VIEW IF EXISTS v_leave_requests")
        conn.execute(
            """
            CREATE VIEW v_leave_requests AS
            SELECT
                lr.request_id,
                lr.employee_id,
                e.full_name,
                e.department_id,
                d.name AS department_name,
                lr.leave_type,
                lr.from_date,
                lr.to_date,
                substr(lr.from_date, 1, 7) AS period,
                CASE
                    WHEN lr.leave_unit = 'hourly' AND lr.leave_hours IS NOT NULL
                        THEN ROUND(lr.leave_hours / 8.0, 4)
                    ELSE ROUND(julianday(lr.to_date) - julianday(lr.from_date) + 1.0, 4)
                END AS leave_days,
                lr.reason,
                lr.status,
                lr.requires_executive_approval,
                lr.reviewed_by,
                reviewer.full_name AS reviewer_name,
                lr.reviewed_at,
                lr.decision_note,
                lr.created_at,
                lr.leave_unit,
                lr.start_time,
                lr.end_time,
                lr.leave_hours,
                lr.updated_at
            FROM leave_requests lr
            JOIN employees e ON e.employee_id = lr.employee_id
            JOIN departments d ON d.department_id = e.department_id
            LEFT JOIN employees reviewer ON reviewer.employee_id = lr.reviewed_by
            """
        )
        if _sqlite_table_exists(conn, "attendance") and _sqlite_table_exists(conn, "holidays"):
            conn.execute("DROP VIEW IF EXISTS v_attendance_daily")
            conn.execute(
                """
                CREATE VIEW v_attendance_daily AS
                SELECT
                    a.id,
                    a.employee_id,
                    e.full_name,
                    e.department_id,
                    d.name AS department_name,
                    a.work_date,
                    substr(a.work_date, 1, 7) AS period,
                    a.check_in,
                    a.check_out,
                    a.status,
                    a.source,
                    CASE
                        WHEN a.status = 'present'
                             AND a.check_in IS NOT NULL
                             AND (julianday(a.check_in) - julianday(a.work_date || ' ' || COALESCE(
                                 (
                                     SELECT CASE
                                         WHEN MAX(lr.end_time) >= '12:00' AND MAX(lr.end_time) < '13:00' THEN '13:00'
                                         ELSE MAX(lr.end_time)
                                     END
                                     FROM leave_requests lr
                                     WHERE lr.employee_id = a.employee_id
                                       AND lr.status = 'approved'
                                       AND lr.leave_unit = 'hourly'
                                       AND lr.from_date = a.work_date
                                       AND lr.start_time IS NOT NULL
                                       AND lr.end_time IS NOT NULL
                                       AND lr.start_time <= '08:30'
                                 ),
                                 '08:30'
                             ) || ':00')) * 1440.0 > 5.0
                        THEN CAST(ROUND((julianday(a.check_in) - julianday(a.work_date || ' ' || COALESCE(
                                 (
                                     SELECT CASE
                                         WHEN MAX(lr.end_time) >= '12:00' AND MAX(lr.end_time) < '13:00' THEN '13:00'
                                         ELSE MAX(lr.end_time)
                                     END
                                     FROM leave_requests lr
                                     WHERE lr.employee_id = a.employee_id
                                       AND lr.status = 'approved'
                                       AND lr.leave_unit = 'hourly'
                                       AND lr.from_date = a.work_date
                                       AND lr.start_time IS NOT NULL
                                       AND lr.end_time IS NOT NULL
                                       AND lr.start_time <= '08:30'
                                 ),
                                 '08:30'
                             ) || ':00')) * 1440.0) AS INTEGER)
                        ELSE 0
                    END AS late_minutes,
                    CASE
                        WHEN a.status = 'present'
                             AND a.check_in IS NOT NULL
                             AND (julianday(a.check_in) - julianday(a.work_date || ' ' || COALESCE(
                                 (
                                     SELECT CASE
                                         WHEN MAX(lr.end_time) >= '12:00' AND MAX(lr.end_time) < '13:00' THEN '13:00'
                                         ELSE MAX(lr.end_time)
                                     END
                                     FROM leave_requests lr
                                     WHERE lr.employee_id = a.employee_id
                                       AND lr.status = 'approved'
                                       AND lr.leave_unit = 'hourly'
                                       AND lr.from_date = a.work_date
                                       AND lr.start_time IS NOT NULL
                                       AND lr.end_time IS NOT NULL
                                       AND lr.start_time <= '08:30'
                                 ),
                                 '08:30'
                             ) || ':00')) * 1440.0 > 5.0
                        THEN 1 ELSE 0
                    END AS is_late,
                    CASE
                        WHEN a.status = 'present' AND a.check_in IS NOT NULL AND a.check_out IS NOT NULL THEN
                            ROUND(
                                MAX(
                                    0.0,
                                    (julianday(a.check_out) - julianday(a.check_in)) * 24.0
                                    - CASE
                                        WHEN (julianday(a.check_out) - julianday(a.check_in)) * 24.0 > 5.0 THEN 1.0
                                        ELSE 0.0
                                      END
                                    - COALESCE(
                                        (
                                            SELECT SUM(
                                                MAX(
                                                    0.0,
                                                    (
                                                        MIN(julianday(a.check_out), julianday(a.work_date || ' ' || lr.end_time || ':00'))
                                                        - MAX(julianday(a.check_in), julianday(a.work_date || ' ' || lr.start_time || ':00'))
                                                    ) * 24.0
                                                    - CASE
                                                        WHEN (julianday(a.check_out) - julianday(a.check_in)) * 24.0 > 5.0 THEN
                                                            MAX(
                                                                0.0,
                                                                (
                                                                    MIN(
                                                                        MIN(julianday(a.check_out), julianday(a.work_date || ' ' || lr.end_time || ':00')),
                                                                        julianday(a.work_date || ' 13:00:00')
                                                                    )
                                                                    - MAX(
                                                                        MAX(julianday(a.check_in), julianday(a.work_date || ' ' || lr.start_time || ':00')),
                                                                        julianday(a.work_date || ' 12:00:00')
                                                                    )
                                                                ) * 24.0
                                                            )
                                                        ELSE 0.0
                                                      END
                                                )
                                            )
                                            FROM leave_requests lr
                                            WHERE lr.employee_id = a.employee_id
                                              AND lr.status = 'approved'
                                              AND lr.leave_unit = 'hourly'
                                              AND lr.from_date = a.work_date
                                              AND lr.start_time IS NOT NULL
                                              AND lr.end_time IS NOT NULL
                                        ),
                                        0.0
                                    )
                                ),
                                2
                            )
                        ELSE 0.0
                    END AS work_hours,
                    CASE WHEN CAST(strftime('%w', a.work_date) AS INTEGER) IN (0, 6) THEN 1 ELSE 0 END AS is_weekend,
                    CASE WHEN h.holiday_date IS NOT NULL THEN 1 ELSE 0 END AS is_holiday
                FROM attendance a
                JOIN employees e ON e.employee_id = a.employee_id
                JOIN departments d ON d.department_id = e.department_id
                LEFT JOIN holidays h ON h.holiday_date = a.work_date
                """
            )
        changes.append("ensured sqlite leave_requests hourly columns, v_leave_requests & v_attendance_daily")

    return {"engine": "sqlite", "changes": changes}


def migrate_supabase_auth_schema(db_path: Optional[Path | str] = None) -> Dict[str, Any]:
    """Run non-destructive Supabase Auth linking & invitation metadata migration on SQLite or Supabase PG."""
    conn = get_connection(db_path=db_path, readonly=False)
    try:
        schema_res = ensure_supabase_auth_schema(conn)
        conn.commit()
        return {"schema": schema_res}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Non-destructive 5-role RBAC database migration")
    parser.add_argument("--db", type=str, default=None, help="Optional SQLite DB path (defaults to DATABASE_URL)")
    parser.add_argument("--no-seed-accounts", action="store_true", help="Skip creating/upgrading dev admin & director accounts")
    args = parser.parse_args()
    summary = migrate_rbac_5_roles(db_path=args.db, seed_demo_accounts=not args.no_seed_accounts)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
