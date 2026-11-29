-- CHỈ ĐỌC: dùng trên Supabase SQL Editor hoặc psql với tài khoản được phép xem catalog.
-- Không có DDL/DML/migration. Lưu kết quả riêng; không xuất dữ liệu nhân viên hay secret.
-- Đối chiếu kết quả với backend/app/db/schema_postgres.sql trước khi lập migration.
-- Nếu không đủ quyền xem một catalog, ghi nhận lỗi và chạy lại bằng tài khoản kiểm toán phù hợp.

-- 1. Môi trường và role của chính phiên kiểm tra (không chứa connection string).
SELECT current_database() AS database_name,
       current_schema() AS current_schema_name,
       session_user AS session_role,
       current_user AS effective_role,
       current_setting('transaction_read_only', true) AS transaction_read_only;

-- 2. Bảng mục tiêu: NULL ở relkind nghĩa là chưa thấy bảng trong public.
WITH target(table_name) AS (
  VALUES ('employees'), ('users'), ('attendance'), ('leave_requests'),
         ('attendance_policies'), ('holidays'), ('kiosk_devices'),
         ('face_profiles'), ('face_consent_records'), ('face_scan_logs'),
         ('face_punch_events')
)
SELECT t.table_name, c.oid::regclass AS found_as, c.relkind,
       pg_get_userbyid(c.relowner) AS owner_role,
       c.relrowsecurity AS rls_enabled, c.relforcerowsecurity AS rls_forced
FROM target t
LEFT JOIN pg_namespace n ON n.nspname = 'public'
LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = t.table_name
ORDER BY t.table_name;

-- 3. Cột: kiểu, NULL, DEFAULT, identity/generated. Không đọc giá trị trong bảng.
SELECT c.relname AS table_name, a.attnum AS ordinal_position, a.attname AS column_name,
       format_type(a.atttypid, a.atttypmod) AS data_type,
       a.attnotnull AS not_null, a.attidentity AS identity_kind,
       a.attgenerated AS generated_kind,
       pg_get_expr(d.adbin, d.adrelid) AS default_expression
FROM pg_namespace n
JOIN pg_class c ON c.relnamespace = n.oid
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
WHERE n.nspname = 'public'
  AND c.relname IN ('employees','users','attendance','leave_requests',
                    'attendance_policies','holidays','kiosk_devices',
                    'face_profiles','face_consent_records','face_scan_logs',
                    'face_punch_events')
  AND c.relkind IN ('r','p')
ORDER BY c.relname, a.attnum;

-- 4. Tất cả PK, FK, UNIQUE, CHECK của các bảng mục tiêu; xem cả FK đi đâu.
SELECT c.relname AS table_name, con.conname AS constraint_name,
       CASE con.contype WHEN 'p' THEN 'PRIMARY KEY'
                         WHEN 'f' THEN 'FOREIGN KEY'
                         WHEN 'u' THEN 'UNIQUE'
                         WHEN 'c' THEN 'CHECK'
                         WHEN 'x' THEN 'EXCLUSION'
                         ELSE con.contype::text END AS constraint_type,
       pg_get_constraintdef(con.oid, true) AS definition
FROM pg_namespace n
JOIN pg_class c ON c.relnamespace = n.oid
JOIN pg_constraint con ON con.conrelid = c.oid
WHERE n.nspname = 'public'
  AND c.relname IN ('employees','users','attendance','leave_requests',
                    'attendance_policies','holidays','kiosk_devices',
                    'face_profiles','face_consent_records','face_scan_logs',
                    'face_punch_events')
ORDER BY c.relname, constraint_type, con.conname;

-- 5. Index, kể cả unique/partial index và index do constraint tạo.
SELECT tbl.relname AS table_name, idx.relname AS index_name,
       i.indisunique AS is_unique, i.indisprimary AS is_primary,
       pg_get_indexdef(i.indexrelid) AS index_definition
FROM pg_namespace n
JOIN pg_class tbl ON tbl.relnamespace = n.oid
JOIN pg_index i ON i.indrelid = tbl.oid
JOIN pg_class idx ON idx.oid = i.indexrelid
WHERE n.nspname = 'public'
  AND tbl.relname IN ('employees','users','attendance','leave_requests',
                      'attendance_policies','holidays','kiosk_devices',
                      'face_profiles','face_consent_records','face_scan_logs',
                      'face_punch_events')
ORDER BY tbl.relname, idx.relname;

-- 6. RLS policies thực tế; không có dòng nào nghĩa là không thấy policy.
SELECT schemaname, tablename, policyname, permissive, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN ('employees','users','attendance','leave_requests',
                    'attendance_policies','holidays','kiosk_devices',
                    'face_profiles','face_consent_records','face_scan_logs',
                    'face_punch_events')
ORDER BY tablename, policyname;

-- 7. Vai trò Supabase và role hiện tại: BYPASSRLS/SUPERUSER là điểm phải kiểm tra.
SELECT rolname, rolsuper, rolbypassrls, rolinherit, rolcanlogin
FROM pg_roles
WHERE rolname IN ('anon','authenticated','service_role', current_user)
ORDER BY rolname;

-- 8. Quyền hiệu lực trên từng bảng cho anon/authenticated/service_role/current_user.
-- NULL: role hoặc bảng không tồn tại/không nhìn thấy. TRUE của service_role
-- không chứng minh browser được phép đọc; phải đối chiếu chính xác role backend.
WITH target(table_name) AS (
  VALUES ('employees'), ('attendance'), ('kiosk_devices'),
         ('face_profiles'), ('face_consent_records'), ('face_scan_logs'),
         ('face_punch_events')
), target_role(role_name) AS (
  VALUES ('anon'), ('authenticated'), ('service_role'), (current_user::text)
)
SELECT t.table_name, tr.role_name,
       CASE WHEN c.oid IS NULL OR r.oid IS NULL THEN NULL
            ELSE has_table_privilege(r.oid, c.oid, 'SELECT') END AS can_select,
       CASE WHEN c.oid IS NULL OR r.oid IS NULL THEN NULL
            ELSE has_table_privilege(r.oid, c.oid, 'INSERT') END AS can_insert,
       CASE WHEN c.oid IS NULL OR r.oid IS NULL THEN NULL
            ELSE has_table_privilege(r.oid, c.oid, 'UPDATE') END AS can_update,
       CASE WHEN c.oid IS NULL OR r.oid IS NULL THEN NULL
            ELSE has_table_privilege(r.oid, c.oid, 'DELETE') END AS can_delete
FROM target t
CROSS JOIN target_role tr
LEFT JOIN pg_namespace n ON n.nspname = 'public'
LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = t.table_name
LEFT JOIN pg_roles r ON r.rolname = tr.role_name
ORDER BY t.table_name, tr.role_name;

-- 9. Explicit ACL/grants, để tìm quyền PUBLIC hoặc role trung gian.
SELECT c.relname AS table_name,
       CASE WHEN acl.grantee = 0 THEN 'PUBLIC'
            ELSE pg_get_userbyid(acl.grantee) END AS grantee,
       pg_get_userbyid(acl.grantor) AS grantor,
       acl.privilege_type, acl.is_grantable
FROM pg_namespace n
JOIN pg_class c ON c.relnamespace = n.oid
CROSS JOIN LATERAL aclexplode(COALESCE(c.relacl, acldefault('r', c.relowner))) acl
WHERE n.nspname = 'public'
  AND c.relname IN ('employees','attendance','kiosk_devices',
                    'face_profiles','face_consent_records','face_scan_logs',
                    'face_punch_events')
  AND c.relkind IN ('r','p')
ORDER BY c.relname, grantee, acl.privilege_type;

-- 10. View attendance: tồn tại và security_invoker hay không.
SELECT c.relname AS view_name, c.reloptions AS view_options
FROM pg_namespace n
JOIN pg_class c ON c.relnamespace = n.oid
WHERE n.nspname = 'public'
  AND c.relname IN ('v_attendance_daily','v_employees','v_leave_requests')
  AND c.relkind = 'v'
ORDER BY c.relname;
