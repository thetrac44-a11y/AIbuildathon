# Hướng dẫn cấu hình Supabase Auth, Email Invitation & Custom SMTP — HR Attendance Copilot

Tài liệu này hướng dẫn chi tiết các bước cấu hình bắt buộc trên **Supabase Dashboard** và biến môi trường để luồng **Mời nhân viên qua Email (Invitation)**, **Thiết lập mật khẩu lần đầu**, **Đăng nhập Supabase Auth (ES256 JWKS)**, **Đặt lại mật khẩu**, và **Di chuyển 80 tài khoản hiện có (Hybrid Migration)** hoạt động ổn định trong môi trường Local và Production.

---

## 1. Biến môi trường bắt buộc (Backend vs Frontend)

> **QUY TẮC BẢO MẬT TUYỆT ĐỐI:**
> - `SUPABASE_SECRET_KEY` (hoặc `service_role` key) **CHỈ ĐƯỢC ĐẶT Ở BACKEND** (`backend/.env`).
> - **TUYỆT ĐỐI KHÔNG** đưa `SUPABASE_SECRET_KEY` vào `frontend/.env` hoặc bất kỳ biến `VITE_*` nào.

### 1.1. Backend (`backend/.env`)

```env
DATABASE_URL=postgresql://...
SUPABASE_URL=https://<project-ref>.supabase.co
SUPABASE_ANON_KEY=<Publishable / Anon Key từ Supabase Dashboard>
SUPABASE_SECRET_KEY=<Secret Key từ Supabase Dashboard - CHỈ BACKEND>
SUPABASE_AUTH_ENABLED=true

# Giữ chế độ hybrid trong suốt quá trình chuyển đổi 80 tài khoản hiện có.
# Chỉ chuyển sang supabase_only khi 100% tài khoản hoạt động đã kích hoạt Supabase Auth.
AUTH_MIGRATION_MODE=hybrid

APP_BASE_URL=http://localhost:5173
SUPABASE_AUTH_REDIRECT_URL=http://localhost:5173/auth/callback
SUPABASE_INVITE_EXPIRY_SECONDS=86400

# Đặt true SAU KHI bạn đã cấu hình Custom SMTP thành công trên Supabase Dashboard
SUPABASE_SMTP_CONFIGURED=false
```

### 1.2. Frontend (`frontend/.env`)

Tạo file `frontend/.env` từ `frontend/.env.example`:

```env
VITE_API_BASE_URL=/api
VITE_ALLOW_MANAGER_EMPLOYEE_READ=true
VITE_SUPABASE_URL=https://<project-ref>.supabase.co
VITE_SUPABASE_ANON_KEY=<Publishable / Anon Key từ Supabase Dashboard>
```

**Nơi lấy `SUPABASE_ANON_KEY` (Publishable Key):**
1. Đăng nhập **Supabase Dashboard** → chọn project HR Attendance Copilot.
2. Vào **Project Settings** → **API Keys**.
3. Copy khóa **Publishable key (`sb_publishable_...`)** hoặc **anon public key** dán vào `VITE_SUPABASE_ANON_KEY` (Frontend) và `SUPABASE_ANON_KEY` (Backend).

---

## 2. Cấu hình Authentication trên Supabase Dashboard

### 2.1. Providers → Email
1. Vào **Authentication** → **Providers** → **Email**.
2. Đảm bảo:
   - **Enable Email provider**: `ON`
   - **Confirm email**: `ON` (bắt buộc xác nhận email cho tài khoản mới/đổi email)
   - **Secure email change**: `ON` (yêu cầu xác minh khi đổi email qua luồng đổi email chính thức)
   - **Email OTP Expiration**: đặt **`86400`** giây (24 giờ) để đồng bộ với biến `SUPABASE_INVITE_EXPIRY_SECONDS=86400` trên Backend.

### 2.2. URL Configuration (Site URL & Redirect URLs)
1. Vào **Authentication** → **URL Configuration**.
2. **Site URL**:
   - Môi trường Local Dev: `http://localhost:5173`
   - Môi trường Production: `https://<your-production-domain>`
3. **Redirect URLs** (nhấn **Add URL** cho đầy đủ các đường dẫn sau):

   **Local Development:**
   - `http://localhost:5173/auth/callback`
   - `http://localhost:5173/accept-invitation`
   - `http://localhost:5173/set-password`
   - `http://localhost:5173/reset-password`

   **Production (thay `<your-domain>` bằng domain thực tế):**
   - `https://<your-domain>/auth/callback`
   - `https://<your-domain>/accept-invitation`
   - `https://<your-domain>/set-password`
   - `https://<your-domain>/reset-password`

> **Lưu ý quan trọng:** Nếu URL trong `SUPABASE_AUTH_REDIRECT_URL` hoặc `/reset-password` chưa nằm trong danh sách **Redirect URLs** trên Supabase Dashboard, Supabase Auth sẽ tự động từ chối hoặc chuyển hướng sai về Site URL gốc.

---

## 3. Mẫu Email Tiếng Việt chuẩn Doanh Nghiệp (Email Templates)

Vào **Authentication** → **Email Templates** và cập nhật 2 mẫu sau:

### 3.1. Invite User (Lời mời kích hoạt tài khoản nhân viên)
- **Subject:** `[HR Attendance Copilot] Lời mời kích hoạt tài khoản nhân viên`
- **Body (HTML):**

```html
<div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 560px; margin: 0 auto; padding: 24px; color: #0f172a; border: 1px solid #e2e8f0; border-radius: 12px;">
  <h2 style="color: #1e3a8a; margin-top: 0;">Chào mừng bạn đến với HR Attendance Copilot</h2>
  <p style="font-size: 14px; line-height: 1.6;">
    Bộ phận Nhân sự (HR) đã khởi tạo tài khoản đăng nhập cho bạn trên hệ thống quản lý chấm công và nhân sự <strong>HR Attendance Copilot</strong>.
  </p>
  <p style="font-size: 14px; line-height: 1.6;">
    Vui lòng nhấn nút bên dưới để xác nhận tài khoản và tự thiết lập mật khẩu đăng nhập lần đầu:
  </p>
  <p style="margin: 24px 0; text-align: center;">
    <a href="{{ .ConfirmationURL }}" style="display: inline-block; background-color: #2563eb; color: #ffffff; text-decoration: none; font-weight: 600; font-size: 14px; padding: 12px 24px; border-radius: 8px;">
      Kích hoạt tài khoản &amp; Thiết lập mật khẩu
    </a>
  </p>
  <p style="font-size: 12px; color: #475569; line-height: 1.5;">
    • Liên kết này chỉ sử dụng được một lần và có hiệu lực trong vòng <strong>24 giờ</strong>.<br/>
    • Nếu liên kết hết hạn, vui lòng liên hệ bộ phận Nhân sự (HR) để được gửi lại lời mời mới.<br/>
    • Không chia sẻ email hoặc liên kết kích hoạt này cho bất kỳ ai.
  </p>
</div>
```

### 3.2. Reset Password (Đặt lại mật khẩu)
- **Subject:** `[HR Attendance Copilot] Yêu cầu đặt lại mật khẩu đăng nhập`
- **Body (HTML):**

```html
<div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 560px; margin: 0 auto; padding: 24px; color: #0f172a; border: 1px solid #e2e8f0; border-radius: 12px;">
  <h2 style="color: #1e3a8a; margin-top: 0;">Yêu cầu đặt lại mật khẩu</h2>
  <p style="font-size: 14px; line-height: 1.6;">
    Chúng tôi nhận được yêu cầu đặt lại mật khẩu cho tài khoản gắn với địa chỉ email này trên hệ thống <strong>HR Attendance Copilot</strong>.
  </p>
  <p style="margin: 24px 0; text-align: center;">
    <a href="{{ .ConfirmationURL }}" style="display: inline-block; background-color: #1e3a8a; color: #ffffff; text-decoration: none; font-weight: 600; font-size: 14px; padding: 12px 24px; border-radius: 8px;">
      Đặt lại mật khẩu mới
    </a>
  </p>
  <p style="font-size: 12px; color: #475569; line-height: 1.5;">
    Nếu bạn không gửi yêu cầu này, vui lòng bỏ qua email — mật khẩu hiện tại của bạn vẫn an toàn.
  </p>
</div>
```

---

## 4. Cấu hình Custom SMTP (Bắt buộc trước khi di chuyển 80 tài khoản)

Dịch vụ email mặc định (Built-in Email) của Supabase chỉ dùng cho thử nghiệm cục bộ và bị giới hạn tốc độ rất chặt (chỉ vài email/giờ). **Không chạy Bulk Invite cho 80 tài khoản khi chưa bật Custom SMTP.**

1. Chọn nhà cung cấp SMTP uy tín: **Resend**, **Postmark**, **SendGrid**, **AWS SES**, hoặc **Google Workspace SMTP Relay**.
2. Xác thực domain gửi email (bản ghi **SPF**, **DKIM**, **DMARC** trên DNS).
3. Vào **Supabase Dashboard** → **Project Settings** → **Authentication** → **SMTP Settings**.
4. Bật **Enable Custom SMTP** và điền:
   - **Sender email**: ví dụ `no-reply@<your-domain>`
   - **Sender name**: `HR Attendance Copilot`
   - **Host / Port**: theo nhà cung cấp (thường port `587` STARTTLS hoặc `465` SSL)
   - **Username / Password (API Key)**: từ nhà cung cấp SMTP
   - **Minimum interval per user**: `60` giây
5. Cập nhật `SUPABASE_SMTP_CONFIGURED=true` trong `backend/.env` và khởi động lại Backend.

---

## 5. Checklist kiểm tra RLS & Bảo mật Database

Migration `backend/app/db/migrations_supabase_auth.sql` đã được chạy trên Supabase PostgreSQL và đảm bảo:
- `public.users.password_hash` cho phép `NULL` (tài khoản mời mới không lưu mật khẩu cục bộ).
- `public.users.auth_user_id` là `UUID UNIQUE REFERENCES auth.users(id) ON DELETE SET NULL`.
- `public.users.auth_status` có ràng buộc `CHECK (auth_status IN ('legacy', 'invitation_pending', 'invite_failed', 'invite_expired', 'active', 'disabled'))`.
- `public.account_invitations` đã bật **Row Level Security (RLS)**, đã **REVOKE ALL** khỏi `anon` và `authenticated`, chỉ cấp quyền cho `service_role` / Backend kết nối trực tiếp.
- Mọi kiểm tra phân quyền RBAC trên Backend đọc trực tiếp từ `employees.role` + `roles` + `permissions` + `role_permissions` (tuyệt đối không tin `user_metadata.role` trong JWT).

---

## 6. Quy trình di chuyển 80 tài khoản hiện có an toàn (Zero-Downtime Hybrid Rollout)

1. **Bước 1 — Kiểm tra Dry-Run (không gửi email):**
   - Đăng nhập tài khoản **Admin** → mở `/admin/accounts/migration`.
   - Kiểm tra báo cáo Dry-Run: số tài khoản legacy đủ điều kiện, các tài khoản lệch email / trùng auth user, và nhân viên chưa có tài khoản (như `NV081`).
2. **Bước 2 — Kiểm thử thực tế trên 1 email test duy nhất:**
   - Gửi lời mời cho **1 nhân viên thử nghiệm** (hoặc `NV081`) → xác nhận email đến hộp thư → mở link `/auth/callback` → `/accept-invitation` → `/set-password` → đăng nhập lại bằng mật khẩu mới → kiểm tra RBAC hoạt động chuẩn xác.
3. **Bước 3 — Gửi lời mời theo từng đợt nhỏ (Batch 10–25 nhân viên):**
   - Sau khi đã bật **Custom SMTP**, chọn từng nhóm 10–25 nhân viên trên `/admin/accounts/migration` → xem bản Preview → bấm xác nhận gửi.
   - Hệ thống tự động giữ nguyên đăng nhập legacy cho những ai chưa kích hoạt, và tự động vô hiệu hóa đăng nhập legacy ngay khi nhân viên hoàn tất đặt mật khẩu Supabase Auth.
4. **Bước 4 — Chuyển sang `supabase_only` (chỉ sau khi 100% đã kích hoạt):**
   - Khi cột **Legacy** về `0` và toàn bộ nhân viên hoạt động đều ở trạng thái `active`, đổi `AUTH_MIGRATION_MODE=supabase_only` trong `backend/.env` và khởi động lại Backend.
