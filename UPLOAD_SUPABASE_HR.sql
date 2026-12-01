-- Run this entire file in Supabase SQL Editor.
-- The DOCX has no Word tables. Its four policy sections go into one RAG table.
-- Creates hr_attendance_copilot_documents and inserts 60 chunks.
-- Embeddings remain NULL until generated with a 768-dimensional model.
-- For Gemini embedding, request output_dimensionality=768 for both documents and queries.
-- All source documents are DỰ THẢO; [*] marks proposed values.

begin;

-- 1. Enable pgvector in Supabase's extensions schema.
create schema if not exists extensions;
create extension if not exists vector with schema extensions;
set local search_path = public, extensions;

-- 2. Store each article as a separate document chunk.
create table if not exists public.hr_attendance_copilot_documents (
  id bigserial primary key,
  chunk_id text unique,
  content text not null,
  metadata jsonb not null,
  embedding vector(768)
);

create index if not exists hr_attendance_copilot_embedding_hnsw
  on public.hr_attendance_copilot_documents using hnsw (embedding vector_cosine_ops);
create index if not exists hr_attendance_copilot_metadata_gin
  on public.hr_attendance_copilot_documents using gin (metadata);

alter table public.hr_attendance_copilot_documents enable row level security;
revoke all on public.hr_attendance_copilot_documents from anon, authenticated;
grant select on public.hr_attendance_copilot_documents to service_role;

-- 3. Load the source text and metadata. Re-running updates existing chunk IDs.
insert into public.hr_attendance_copilot_documents (chunk_id, content, metadata) values
  ('HR-BUNDLE-001-introduction', 'BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ – HR ATTENDANCE COPILOT
Phiên bản: 1.0 (DỰ THẢO) · Đơn vị ban hành: Phòng Nhân sự · Dùng làm: nguồn dữ liệu RAG cho HR Attendance Copilot
Bộ tài liệu gồm 4 phần, mỗi phần có mã và phiên bản riêng, các "Điều" viết độc lập để dễ truy xuất:
Nội quy lao động (HR-POL-001)
Quy chế chấm công (HR-ATT-001)
Quy định nghỉ phép (HR-LEA-001)
Quy tắc cảnh báo chấm công R1–R8 (HR-ALR-001)
Nội dung có dấu [*] là đề xuất mặc định, cần Công ty xác nhận trước khi đưa vào hệ thống.', '{"document_id":"HR-BUNDLE-001","document_title":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ – HR ATTENDANCE COPILOT","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"introduction","article":null,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ – HR ATTENDANCE COPILOT","chunk_id":"HR-BUNDLE-001-introduction"}'::jsonb),
  ('HR-POL-001-introduction', 'NỘI QUY LAO ĐỘNG
Mã tài liệu: HR-POL-001 · Phiên bản: 1.0 (DỰ THẢO) · Đơn vị ban hành: Phòng Nhân sự · Ngày hiệu lực: [ngày/tháng/năm]
Phạm vi áp dụng: Toàn bộ người lao động của [TÊN CÔNG TY] (khoảng 100 nhân sự).
Lưu ý khi dùng làm dữ liệu RAG: Các nội dung có dấu [*] là giá trị đề xuất mặc định, cần Ban lãnh đạo/Phòng Nhân sự xác nhận trước khi đưa vào hệ thống. Các nội dung ghi "Căn cứ" dựa trên Bộ luật Lao động 2019 và Nghị định 145/2020/NĐ-CP. Công ty có từ 10 người lao động trở lên bắt buộc có nội quy lao động bằng văn bản và phải đăng ký tại cơ quan quản lý nhà nước về lao động cấp tỉnh trong 10 ngày kể từ ngày ban hành.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"introduction","article":null,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"NỘI QUY LAO ĐỘNG","chunk_id":"HR-POL-001-introduction"}'::jsonb),
  ('HR-POL-001-article-01', 'Chương I. QUY ĐỊNH CHUNG
Điều 1. Mục đích và đối tượng áp dụng
Nội quy lao động này quy định thời giờ làm việc, thời giờ nghỉ ngơi, trật tự tại nơi làm việc, an toàn lao động, bảo vệ tài sản và bí mật kinh doanh, hành vi vi phạm kỷ luật và hình thức xử lý kỷ luật tại [TÊN CÔNG TY] (sau đây gọi là "Công ty"). Nội quy áp dụng cho mọi người lao động đang làm việc tại Công ty, gồm nhân viên chính thức, nhân viên thử việc và nhân viên hợp đồng thời vụ.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":1,"chapter":"Chương I. QUY ĐỊNH CHUNG","rule_code":null,"has_proposed_values":false,"title":"Điều 1. Mục đích và đối tượng áp dụng","chunk_id":"HR-POL-001-article-01"}'::jsonb),
  ('HR-POL-001-article-02', 'Điều 2. Căn cứ pháp lý
Nội quy được xây dựng theo Bộ luật Lao động số 45/2019/QH14, Nghị định 145/2020/NĐ-CP hướng dẫn Bộ luật Lao động và các quy định pháp luật hiện hành. Khi nội quy trái với pháp luật thì áp dụng pháp luật.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":2,"chapter":"Chương I. QUY ĐỊNH CHUNG","rule_code":null,"has_proposed_values":false,"title":"Điều 2. Căn cứ pháp lý","chunk_id":"HR-POL-001-article-02"}'::jsonb),
  ('HR-POL-001-article-03', 'Điều 3. Các văn bản liên quan
Nội quy này được áp dụng cùng với: Quy chế chấm công (HR-ATT-001), Quy định nghỉ phép (HR-LEA-001), Quy định làm thêm giờ (HR-OT-001) và Quy tắc cảnh báo chấm công R1–R8 (HR-ALR-001).', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":3,"chapter":"Chương I. QUY ĐỊNH CHUNG","rule_code":null,"has_proposed_values":false,"title":"Điều 3. Các văn bản liên quan","chunk_id":"HR-POL-001-article-03"}'::jsonb),
  ('HR-POL-001-article-04', 'Chương II. THỜI GIỜ LÀM VIỆC VÀ THỜI GIỜ NGHỈ NGƠI
Điều 4. Thời giờ làm việc
Thời giờ làm việc bình thường: không quá 8 giờ/ngày và không quá 48 giờ/tuần (Căn cứ: Điều 105 Bộ luật Lao động 2019).
Ca làm việc hành chính tại Công ty: 08:00 – 17:00, từ Thứ Hai đến Thứ Sáu [*].
Tổng thời gian làm việc thực tế mỗi ngày: 8 giờ, chưa tính giờ nghỉ trưa [*].
Thứ Bảy, Chủ Nhật là ngày nghỉ hằng tuần [*].', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":4,"chapter":"Chương II. THỜI GIỜ LÀM VIỆC VÀ THỜI GIỜ NGHỈ NGƠI","rule_code":null,"has_proposed_values":true,"title":"Điều 4. Thời giờ làm việc","chunk_id":"HR-POL-001-article-04"}'::jsonb),
  ('HR-POL-001-article-05', 'Điều 5. Thời giờ nghỉ giữa ca
Người lao động được nghỉ giữa ca 12:00 – 13:00 (60 phút) [*]. Thời gian nghỉ này không tính vào giờ làm việc.
Theo luật, người làm ca liên tục 6 giờ trở lên được nghỉ giữa giờ ít nhất 30 phút liên tục (Căn cứ: Điều 109 Bộ luật Lao động 2019).', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":5,"chapter":"Chương II. THỜI GIỜ LÀM VIỆC VÀ THỜI GIỜ NGHỈ NGƠI","rule_code":null,"has_proposed_values":true,"title":"Điều 5. Thời giờ nghỉ giữa ca","chunk_id":"HR-POL-001-article-05"}'::jsonb),
  ('HR-POL-001-article-06', 'Điều 6. Nghỉ hằng tuần, nghỉ lễ, nghỉ phép năm
Người lao động được nghỉ hằng tuần ít nhất 24 giờ liên tục, được nghỉ lễ, Tết và nghỉ phép năm hưởng nguyên lương theo pháp luật. Chi tiết xem Quy định nghỉ phép (HR-LEA-001).', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":6,"chapter":"Chương II. THỜI GIỜ LÀM VIỆC VÀ THỜI GIỜ NGHỈ NGƠI","rule_code":null,"has_proposed_values":false,"title":"Điều 6. Nghỉ hằng tuần, nghỉ lễ, nghỉ phép năm","chunk_id":"HR-POL-001-article-06"}'::jsonb),
  ('HR-POL-001-article-07', 'Điều 7. Đi muộn, về sớm
Đi muộn là check-in sau giờ bắt đầu ca (08:00) cộng thời gian ân hạn 10 phút [*].
Về sớm là check-out trước giờ kết thúc ca (17:00) mà không có đơn xin phép được duyệt.
Đi muộn, về sớm có lý do chính đáng phải báo cho trưởng phòng trước khi vi phạm xảy ra hoặc ngay khi có thể và gửi giải trình trên hệ thống.
Tần suất vi phạm được hệ thống ghi nhận qua cảnh báo R1, R2 và R6. Chi tiết trong Quy tắc cảnh báo R1–R8.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":7,"chapter":"Chương II. THỜI GIỜ LÀM VIỆC VÀ THỜI GIỜ NGHỈ NGƠI","rule_code":null,"has_proposed_values":true,"title":"Điều 7. Đi muộn, về sớm","chunk_id":"HR-POL-001-article-07"}'::jsonb),
  ('HR-POL-001-article-08', 'Điều 8. Làm thêm giờ
Chỉ được làm thêm giờ khi có đăng ký và được cấp có thẩm quyền phê duyệt trước. Giới hạn làm thêm giờ theo luật: không quá 50% số giờ làm việc bình thường trong 1 ngày, không quá 40 giờ/tháng và không quá 200 giờ/năm (Căn cứ: Điều 107 Bộ luật Lao động 2019). Chi tiết xem Quy định làm thêm giờ (HR-OT-001).', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":8,"chapter":"Chương II. THỜI GIỜ LÀM VIỆC VÀ THỜI GIỜ NGHỈ NGƠI","rule_code":null,"has_proposed_values":false,"title":"Điều 8. Làm thêm giờ","chunk_id":"HR-POL-001-article-08"}'::jsonb),
  ('HR-POL-001-article-09', 'Chương III. TRẬT TỰ TẠI NƠI LÀM VIỆC
Điều 9. Nghĩa vụ của người lao động
Có mặt đúng giờ, thực hiện chấm công đầy đủ bằng nhận diện khuôn mặt khi bắt đầu và kết thúc ca.
Hoàn thành công việc được giao, tuân thủ sự phân công và chỉ đạo hợp pháp của người quản lý.
Giữ gìn trang phục, tác phong chuyên nghiệp phù hợp môi trường văn phòng.
Bảo quản và sử dụng đúng mục đích tài sản, thiết bị của Công ty.
Giữ bí mật thông tin kinh doanh, dữ liệu khách hàng và dữ liệu nhân sự.
Tuân thủ quy định an toàn lao động, phòng cháy chữa cháy.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":9,"chapter":"Chương III. TRẬT TỰ TẠI NƠI LÀM VIỆC","rule_code":null,"has_proposed_values":false,"title":"Điều 9. Nghĩa vụ của người lao động","chunk_id":"HR-POL-001-article-09"}'::jsonb),
  ('HR-POL-001-article-10', 'Điều 10. Hành vi bị cấm
Chấm công hộ, nhờ người khác chấm công hộ hoặc gian lận dữ liệu chấm công.
Tự ý bỏ vị trí làm việc, tự ý nghỉ không có đơn được duyệt.
Sử dụng rượu, bia, chất kích thích trong giờ làm việc.
Gây mất trật tự, xúc phạm, quấy rối, phân biệt đối xử với đồng nghiệp.
Tiết lộ bí mật kinh doanh, sao chép hoặc mang dữ liệu Công ty ra ngoài trái phép.
Sử dụng tài sản, thiết bị Công ty cho mục đích cá nhân gây thiệt hại hoặc trái quy định.
Cung cấp thông tin sai sự thật trong đơn xin nghỉ, giải trình hoặc hồ sơ nhân sự.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":10,"chapter":"Chương III. TRẬT TỰ TẠI NƠI LÀM VIỆC","rule_code":null,"has_proposed_values":false,"title":"Điều 10. Hành vi bị cấm","chunk_id":"HR-POL-001-article-10"}'::jsonb),
  ('HR-POL-001-article-11', 'Chương IV. KỶ LUẬT LAO ĐỘNG
Điều 11. Nguyên tắc xử lý kỷ luật
Chỉ xử lý kỷ luật khi có hành vi vi phạm được quy định trong nội quy này, có bằng chứng xác thực.
Không áp dụng nhiều hình thức kỷ luật đối với một hành vi vi phạm.
Khi người lao động đồng thời có nhiều hành vi vi phạm thì chỉ áp dụng hình thức kỷ luật nặng nhất.
Không xử lý kỷ luật người lao động đang nghỉ ốm, điều dưỡng, nghỉ phép với sự đồng ý của người sử dụng lao động, đang bị tạm giữ/tạm giam, đang chờ kết quả xác minh, người lao động nữ mang thai, nghỉ thai sản, nuôi con dưới 12 tháng tuổi (Căn cứ: Điều 122 Bộ luật Lao động 2019).
Nghiêm cấm phạt tiền hoặc cắt lương thay cho việc xử lý kỷ luật (Căn cứ: Điều 127 Bộ luật Lao động 2019).', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":11,"chapter":"Chương IV. KỶ LUẬT LAO ĐỘNG","rule_code":null,"has_proposed_values":false,"title":"Điều 11. Nguyên tắc xử lý kỷ luật","chunk_id":"HR-POL-001-article-11"}'::jsonb),
  ('HR-POL-001-article-12', 'Điều 12. Các hình thức xử lý kỷ luật
Theo Điều 124 Bộ luật Lao động 2019, Công ty áp dụng 4 hình thức:
Khiển trách (bằng văn bản).
Kéo dài thời hạn nâng lương không quá 6 tháng.
Cách chức.
Sa thải.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":12,"chapter":"Chương IV. KỶ LUẬT LAO ĐỘNG","rule_code":null,"has_proposed_values":false,"title":"Điều 12. Các hình thức xử lý kỷ luật","chunk_id":"HR-POL-001-article-12"}'::jsonb),
  ('HR-POL-001-article-13', 'Điều 13. Mức độ vi phạm và hình thức xử lý (đề xuất)
Mức 1 – Nhắc nhở: Đi muộn/về sớm 1–2 lần trong tháng; quên chấm công lần đầu trong tháng. Xử lý: nhắc nhở bằng lời hoặc email, ghi nhận trên hệ thống [*].
Mức 2 – Khiển trách bằng văn bản: Đi muộn/về sớm từ 3 lần trở lên trong 1 tháng; nghỉ không phép 1 ngày; vi phạm quy định chấm công từ lần thứ hai trong 3 tháng [*].
Mức 3 – Kéo dài thời hạn nâng lương: Tái phạm trong thời gian đang chịu kỷ luật khiển trách; nghỉ không phép 2–3 ngày trong 1 tháng; gian lận chấm công lần đầu mức nhẹ [*].
Mức 4 – Cách chức: Vi phạm nghiêm trọng của người giữ chức vụ quản lý, hoặc người quản lý cố ý bao che, phê duyệt sai gây hậu quả [*].
Mức 5 – Sa thải: Áp dụng theo Điều 125 Bộ luật Lao động 2019, gồm các trường hợp: trộm cắp, tham ô, đánh bạc, cố ý gây thương tích, sử dụng ma túy tại nơi làm việc; tiết lộ bí mật kinh doanh, bí mật công nghệ hoặc xâm phạm quyền sở hữu trí tuệ; tái phạm khi đang bị kéo dài thời hạn nâng lương hoặc bị cách chức; tự ý bỏ việc 5 ngày cộng dồn trong 1 tháng hoặc 20 ngày cộng dồn trong 1 năm mà không có lý do chính đáng.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":13,"chapter":"Chương IV. KỶ LUẬT LAO ĐỘNG","rule_code":null,"has_proposed_values":true,"title":"Điều 13. Mức độ vi phạm và hình thức xử lý (đề xuất)","chunk_id":"HR-POL-001-article-13"}'::jsonb),
  ('HR-POL-001-article-14', 'Điều 14. Thời hiệu xử lý kỷ luật
Tối đa 6 tháng kể từ ngày hành vi vi phạm xảy ra.
Tối đa 12 tháng đối với hành vi liên quan đến tài chính, tài sản, tiết lộ bí mật công nghệ, bí mật kinh doanh. (Căn cứ: Điều 123 Bộ luật Lao động 2019.)', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":14,"chapter":"Chương IV. KỶ LUẬT LAO ĐỘNG","rule_code":null,"has_proposed_values":false,"title":"Điều 14. Thời hiệu xử lý kỷ luật","chunk_id":"HR-POL-001-article-14"}'::jsonb),
  ('HR-POL-001-article-15', 'Điều 15. Trình tự xử lý kỷ luật
Phòng Nhân sự thu thập chứng cứ chứng minh lỗi của người lao động (dữ liệu chấm công, hình ảnh, email, biên bản...).
Thông báo bằng văn bản cho người lao động, đại diện tổ chức đại diện người lao động tại cơ sở (nếu có), cha mẹ hoặc người đại diện theo pháp luật nếu người lao động dưới 18 tuổi, ít nhất 5 ngày làm việc trước cuộc họp xử lý kỷ luật.
Họp xử lý kỷ luật, có lập biên bản. Người lao động có quyền tự bào chữa hoặc nhờ luật sư/người đại diện bào chữa.
Người có thẩm quyền ban hành quyết định xử lý kỷ luật trong thời hiệu quy định và gửi cho người lao động.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":15,"chapter":"Chương IV. KỶ LUẬT LAO ĐỘNG","rule_code":null,"has_proposed_values":false,"title":"Điều 15. Trình tự xử lý kỷ luật","chunk_id":"HR-POL-001-article-15"}'::jsonb),
  ('HR-POL-001-article-16', 'Điều 16. Thẩm quyền ký quyết định kỷ luật
Giám đốc hoặc người được Giám đốc ủy quyền bằng văn bản ký quyết định xử lý kỷ luật. Trưởng phòng không có thẩm quyền tự ra quyết định kỷ luật mà chỉ đề xuất cho Phòng Nhân sự.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":16,"chapter":"Chương IV. KỶ LUẬT LAO ĐỘNG","rule_code":null,"has_proposed_values":false,"title":"Điều 16. Thẩm quyền ký quyết định kỷ luật","chunk_id":"HR-POL-001-article-16"}'::jsonb),
  ('HR-POL-001-article-17', 'Điều 17. Bồi thường thiệt hại
Người lao động làm hư hỏng dụng cụ, thiết bị hoặc gây thiệt hại tài sản phải bồi thường theo Điều 129 Bộ luật Lao động 2019. Mức khấu trừ lương tối đa hằng tháng không quá 30% tiền lương thực nhận sau khi trừ các khoản bắt buộc.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":17,"chapter":"Chương IV. KỶ LUẬT LAO ĐỘNG","rule_code":null,"has_proposed_values":false,"title":"Điều 17. Bồi thường thiệt hại","chunk_id":"HR-POL-001-article-17"}'::jsonb),
  ('HR-POL-001-article-18', 'Chương V. KHIẾU NẠI VÀ THI HÀNH
Điều 18. Khiếu nại về kỷ luật
Người lao động có quyền khiếu nại quyết định kỷ luật tới Giám đốc trong vòng 10 ngày làm việc [*] kể từ ngày nhận quyết định, hoặc khiếu nại, khởi kiện theo quy định của pháp luật.', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":18,"chapter":"Chương V. KHIẾU NẠI VÀ THI HÀNH","rule_code":null,"has_proposed_values":true,"title":"Điều 18. Khiếu nại về kỷ luật","chunk_id":"HR-POL-001-article-18"}'::jsonb),
  ('HR-POL-001-article-19', 'Điều 19. Hiệu lực thi hành
Nội quy có hiệu lực kể từ ngày [ngày/tháng/năm], sau khi đăng ký với cơ quan quản lý lao động có thẩm quyền và được phổ biến đến toàn thể người lao động. Phòng Nhân sự chịu trách nhiệm hướng dẫn, theo dõi việc thực hiện và đề xuất sửa đổi khi cần.
Đơn vị ban hành: Phòng Nhân sự Người phê duyệt: Giám đốc [TÊN CÔNG TY] Ngày hiệu lực: [ngày/tháng/năm]', '{"document_id":"HR-POL-001","document_title":"NỘI QUY LAO ĐỘNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":19,"chapter":"Chương V. KHIẾU NẠI VÀ THI HÀNH","rule_code":null,"has_proposed_values":false,"title":"Điều 19. Hiệu lực thi hành","chunk_id":"HR-POL-001-article-19"}'::jsonb),
  ('HR-ATT-001-introduction', 'QUY CHẾ CHẤM CÔNG
Mã tài liệu: HR-ATT-001 · Phiên bản: 1.0 (DỰ THẢO) · Đơn vị ban hành: Phòng Nhân sự · Ngày hiệu lực: [ngày/tháng/năm]
Phạm vi áp dụng: Toàn bộ người lao động của [TÊN CÔNG TY]. Chấm công được thực hiện trên hệ thống HR Attendance bằng nhận diện khuôn mặt.
Lưu ý khi dùng làm dữ liệu RAG: Nội dung có dấu [*] là giá trị đề xuất mặc định, cần Công ty xác nhận trước khi đưa vào hệ thống. Chỉ trả lời theo nội dung đã được xác nhận; không tự điền số liệu khi tài liệu chưa nêu.', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"introduction","article":null,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"QUY CHẾ CHẤM CÔNG","chunk_id":"HR-ATT-001-introduction"}'::jsonb),
  ('HR-ATT-001-article-01', 'Điều 1. Ca làm việc và thời gian làm việc
Ca hành chính (mặc định): 08:00 – 17:00, Thứ Hai đến Thứ Sáu [*].
Nghỉ giữa ca: 12:00 – 13:00, không tính vào giờ làm [*].
Số giờ công chuẩn: 8 giờ/ngày.
Ca khác (nếu có, ví dụ ca hỗ trợ khách hàng hoặc ca linh hoạt): do Ban lãnh đạo phê duyệt, Phòng Nhân sự cấu hình trên hệ thống và thông báo cho nhân viên ít nhất 3 ngày làm việc trước khi áp dụng [*].', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":1,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 1. Ca làm việc và thời gian làm việc","chunk_id":"HR-ATT-001-article-01"}'::jsonb),
  ('HR-ATT-001-article-02', 'Điều 2. Quy định check-in và check-out
Nhân viên phải check-in khi bắt đầu ca và check-out khi kết thúc ca bằng nhận diện khuôn mặt tại thiết bị của Công ty.
Thời gian mở check-in: từ 07:00 đến khi kết thúc ca [*]. Thời gian mở check-out: từ 16:30 đến 23:59 trong cùng ngày [*].
Mỗi ngày hệ thống lấy lần check-in đầu tiên và lần check-out cuối cùng để tính công.
Chỉ chấm công cho chính mình. Nghiêm cấm nhờ người khác chấm công hộ, dùng ảnh hoặc video để đánh lừa hệ thống. Vi phạm sẽ bị hệ thống cảnh báo R8 và xử lý kỷ luật theo Nội quy lao động.
Nếu thiết bị lỗi hoặc không nhận diện được khuôn mặt, nhân viên báo ngay cho Phòng Nhân sự trong ngày để được hướng dẫn chấm công bổ sung (xem Điều 5).', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":2,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 2. Quy định check-in và check-out","chunk_id":"HR-ATT-001-article-02"}'::jsonb),
  ('HR-ATT-001-article-03', 'Điều 3. Đi muộn và về sớm
Đi muộn: check-in sau 08:10 (08:00 cộng 10 phút ân hạn) [*]. Số phút đi muộn tính từ 08:00.
Về sớm: check-out trước 17:00 mà không có đơn xin phép được duyệt. Không áp dụng ân hạn cho về sớm [*].
Thời gian đi muộn, về sớm có đơn xin phép được duyệt (nghỉ nửa ngày, xin ra ngoài giờ) không bị tính là vi phạm.
Tổng số giờ làm trong ngày dưới 8 giờ mà không có đơn phê duyệt sẽ bị tính thiếu công tương ứng (xem Điều 7).
Việc ghi nhận cảnh báo và xử lý tần suất vi phạm xem Quy tắc cảnh báo R1–R8 (HR-ALR-001) và Nội quy lao động (HR-POL-001).', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":3,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 3. Đi muộn và về sớm","chunk_id":"HR-ATT-001-article-03"}'::jsonb),
  ('HR-ATT-001-article-04', 'Điều 4. Quên chấm công
Quên chấm công là ngày làm việc mà hệ thống chỉ có check-in hoặc chỉ có check-out, hoặc không có dữ liệu nhưng nhân viên thực tế có làm việc.
Nhân viên gửi yêu cầu bổ sung công trên hệ thống trong vòng 3 ngày làm việc [*] kể từ ngày quên, nêu rõ lý do và giờ vào/ra thực tế. Quá hạn, yêu cầu chỉ được xem xét khi có lý do bất khả kháng và được Trưởng phòng xác nhận.
Người phê duyệt: Trưởng phòng xác nhận nhân viên có làm việc, sau đó Phòng Nhân sự duyệt cuối cùng.
Số lần cho phép: tối đa 3 lần bổ sung công mỗi tháng. Từ lần thứ 4 trở lên cần giải trình và có thể bị xử lý theo Nội quy lao động [*].
Khi chưa được duyệt, ngày quên chấm công được đánh dấu "chờ xử lý" và chưa được tính đủ công.', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":4,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 4. Quên chấm công","chunk_id":"HR-ATT-001-article-04"}'::jsonb),
  ('HR-ATT-001-article-05', 'Điều 5. Chấm công khi thiết bị lỗi hoặc nhận diện thất bại
Báo Phòng Nhân sự qua kênh nội bộ [email/chat] ngay trong ngày.
Phòng Nhân sự xác minh và có thể chấm công thủ công cho nhân viên, kèm ghi chú lý do.
Trường hợp lỗi do thiết bị hoặc hệ thống, nhân viên không bị tính đi muộn hoặc về sớm.', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":5,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 5. Chấm công khi thiết bị lỗi hoặc nhận diện thất bại","chunk_id":"HR-ATT-001-article-05"}'::jsonb),
  ('HR-ATT-001-article-06', 'Điều 6. Làm việc ngoài văn phòng, công tác và làm việc từ xa
Công tác, gặp khách hàng: nhân viên tạo đơn "Công tác/Làm việc ngoài" trước ít nhất 1 ngày làm việc; khi được Trưởng phòng duyệt, ngày đó được tính đủ công mà không cần check-in tại văn phòng [*].
Làm việc từ xa (nếu Công ty cho phép): chỉ áp dụng khi có đơn được duyệt trước; tối đa [số] ngày/tháng [*].', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":6,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 6. Làm việc ngoài văn phòng, công tác và làm việc từ xa","chunk_id":"HR-ATT-001-article-06"}'::jsonb),
  ('HR-ATT-001-article-07', 'Điều 7. Cách tính công
Đủ 1 công: có check-in và check-out hợp lệ và đủ 8 giờ làm việc thực tế (không tính giờ nghỉ trưa), hoặc có đơn nghỉ/bù giờ được duyệt cho phần còn thiếu.
Nửa công (0,5): làm việc từ 4 giờ đến dưới 8 giờ và phần còn lại có đơn nghỉ nửa ngày được duyệt.
Không tính công: ngày không có dữ liệu chấm công và không có đơn nghỉ hoặc yêu cầu bổ sung được duyệt (ghi nhận nghỉ không phép).
Ký hiệu trên bảng công (đề xuất) [*]: X = đi làm đủ công; X/2 = làm nửa ngày; P = nghỉ phép năm; O = nghỉ ốm; L = nghỉ lễ/Tết; R = nghỉ việc riêng có lương; KL = nghỉ không lương; K = nghỉ không phép; CT = công tác; OT = làm thêm giờ.', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":7,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 7. Cách tính công","chunk_id":"HR-ATT-001-article-07"}'::jsonb),
  ('HR-ATT-001-article-08', 'Điều 8. Điều chỉnh bảng công
Chỉ Phòng Nhân sự được quyền chỉnh sửa dữ liệu bảng công trên hệ thống. Trưởng phòng và nhân viên không được tự sửa dữ liệu.
Mỗi lần điều chỉnh phải có yêu cầu của nhân viên, xác nhận của Trưởng phòng và lý do rõ ràng.
Hệ thống lưu lịch sử điều chỉnh gồm: người điều chỉnh, thời điểm, giá trị cũ và mới, lý do. Lịch sử được lưu tối thiểu [2 năm] [*].
Không điều chỉnh dữ liệu sau khi đã chốt công; muốn sửa phải có đề xuất được Giám đốc phê duyệt và được điều chỉnh trong kỳ lương kế tiếp.', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":8,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 8. Điều chỉnh bảng công","chunk_id":"HR-ATT-001-article-08"}'::jsonb),
  ('HR-ATT-001-article-09', 'Điều 9. Chốt công và đối soát
Nhân viên kiểm tra bảng công của mình trên hệ thống và gửi khiếu nại trước ngày 25 hàng tháng [*].
Trưởng phòng xác nhận bảng công của phòng mình trước ngày 27 [*].
Phòng Nhân sự chốt công và chuyển kế toán tính lương trước ngày 28 [*].', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":9,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 9. Chốt công và đối soát","chunk_id":"HR-ATT-001-article-09"}'::jsonb),
  ('HR-ATT-001-article-10', 'Điều 10. Làm thêm giờ
Làm thêm giờ phải đăng ký và được phê duyệt trước. Giờ tăng ca chỉ được tính khi có dữ liệu check-out hợp lệ sau giờ kết thúc ca. Chi tiết xem Quy định làm thêm giờ (HR-OT-001).', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":10,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 10. Làm thêm giờ","chunk_id":"HR-ATT-001-article-10"}'::jsonb),
  ('HR-ATT-001-article-11', 'Điều 11. Trách nhiệm
Nhân viên: chấm công đúng, kiểm tra bảng công, gửi yêu cầu đúng hạn.
Trưởng phòng: xác nhận trung thực các yêu cầu của nhân viên trong phòng, không bao che vi phạm.
Phòng Nhân sự: vận hành hệ thống, xác minh yêu cầu, lưu lịch sử, chốt công.
Ban điều hành: quyết định các trường hợp ngoại lệ vượt thẩm quyền Phòng Nhân sự.', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":11,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 11. Trách nhiệm","chunk_id":"HR-ATT-001-article-11"}'::jsonb),
  ('HR-ATT-001-article-12', 'Điều 12. Bảo mật dữ liệu khuôn mặt
Dữ liệu khuôn mặt là dữ liệu cá nhân nhạy cảm. Công ty chỉ thu thập và sử dụng cho mục đích chấm công, sau khi có sự đồng ý của nhân viên theo Nghị định 13/2023/NĐ-CP về bảo vệ dữ liệu cá nhân. Dữ liệu bị xóa khi nhân viên nghỉ việc theo thời hạn Công ty quy định [*].
Đơn vị ban hành: Phòng Nhân sự Người phê duyệt: Giám đốc [TÊN CÔNG TY] Ngày hiệu lực: [ngày/tháng/năm]', '{"document_id":"HR-ATT-001","document_title":"QUY CHẾ CHẤM CÔNG","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":12,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 12. Bảo mật dữ liệu khuôn mặt","chunk_id":"HR-ATT-001-article-12"}'::jsonb),
  ('HR-LEA-001-introduction', 'QUY ĐỊNH NGHỈ PHÉP
Mã tài liệu: HR-LEA-001 · Phiên bản: 1.0 (DỰ THẢO) · Đơn vị ban hành: Phòng Nhân sự · Ngày hiệu lực: [ngày/tháng/năm]
Phạm vi áp dụng: Toàn bộ người lao động của [TÊN CÔNG TY].
Lưu ý khi dùng làm dữ liệu RAG: Nội dung có dấu [*] là đề xuất của Công ty, cần xác nhận. Nội dung ghi "Căn cứ" dựa trên Bộ luật Lao động 2019, Nghị định 145/2020/NĐ-CP và Luật Bảo hiểm xã hội; chế độ BHXH (ốm, thai sản) có thể thay đổi theo văn bản mới, Phòng Nhân sự cần rà soát trước khi áp dụng.', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"introduction","article":null,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"QUY ĐỊNH NGHỈ PHÉP","chunk_id":"HR-LEA-001-introduction"}'::jsonb),
  ('HR-LEA-001-article-01', 'Điều 1. Phép năm
Người lao động làm việc đủ 12 tháng được nghỉ 12 ngày làm việc hưởng nguyên lương/năm (Căn cứ: Điều 113 Bộ luật Lao động 2019).
Cứ đủ 5 năm làm việc cho Công ty thì được cộng thêm 1 ngày phép.
Người làm chưa đủ 12 tháng: số ngày phép tính theo tỷ lệ số tháng làm việc, tức mỗi tháng làm việc có 1 ngày phép.
Thời gian thử việc được tính vào thời gian làm việc để tính phép năm nếu nhân viên tiếp tục ký hợp đồng lao động chính thức (theo hướng dẫn của Nghị định 145/2020/NĐ-CP).
Năm phép tính từ 01/01 đến 31/12 [*].
Phép năm chỉ được dùng khi đơn nghỉ được duyệt. Ngày nghỉ phép năm được tính là ngày có lương, ký hiệu P trên bảng công.', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":1,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 1. Phép năm","chunk_id":"HR-LEA-001-article-01"}'::jsonb),
  ('HR-LEA-001-article-02', 'Điều 2. Chuyển phép và thanh toán phép chưa nghỉ
Phép năm chưa dùng hết được chuyển sang năm sau tối đa [5] ngày và phải dùng hết trước 31/03 [*]; quá hạn sẽ hết hiệu lực.
Khi nhân viên thôi việc hoặc mất việc mà chưa nghỉ hoặc chưa nghỉ hết phép năm thì được thanh toán bằng tiền lương cho những ngày chưa nghỉ (Căn cứ: Điều 113 Bộ luật Lao động 2019).', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":2,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 2. Chuyển phép và thanh toán phép chưa nghỉ","chunk_id":"HR-LEA-001-article-02"}'::jsonb),
  ('HR-LEA-001-article-03', 'Điều 3. Nghỉ lễ, Tết
Người lao động được nghỉ 11 ngày/năm hưởng nguyên lương (Căn cứ: Điều 112 Bộ luật Lao động 2019):
Tết Dương lịch: 1 ngày (01/01 dương lịch).
Tết Âm lịch: 5 ngày (1 ngày cuối năm và 4 ngày đầu năm âm lịch).
Ngày Chiến thắng: 1 ngày (30/04 dương lịch).
Ngày Quốc tế Lao động: 1 ngày (01/05 dương lịch).
Quốc khánh: 2 ngày (02/09 và 1 ngày liền kề trước hoặc sau).
Giỗ Tổ Hùng Vương: 1 ngày (10/03 âm lịch).
Nếu ngày nghỉ lễ trùng ngày nghỉ hằng tuần thì người lao động được nghỉ bù vào ngày làm việc kế tiếp. Lịch nghỉ lễ và ngày làm bù từng năm do Phòng Nhân sự thông báo theo thông báo của Thủ tướng Chính phủ và Bộ Nội vụ.', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":3,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 3. Nghỉ lễ, Tết","chunk_id":"HR-LEA-001-article-03"}'::jsonb),
  ('HR-LEA-001-article-04', 'Điều 4. Nghỉ ốm (hưởng bảo hiểm xã hội)
Nhân viên đóng BHXH bắt buộc khi ốm đau có xác nhận của cơ sở khám bệnh chữa bệnh hợp pháp thì được nghỉ và hưởng trợ cấp ốm đau từ quỹ BHXH, không phải do Công ty trả lương.
Số ngày nghỉ ốm tối đa trong năm (không tính ngày nghỉ lễ, Tết, ngày nghỉ hằng tuần) theo thời gian đóng BHXH: 30 ngày nếu đóng dưới 15 năm; 40 ngày nếu đóng từ 15 đến dưới 30 năm; 60 ngày nếu đóng từ 30 năm trở lên (theo Luật BHXH; Phòng Nhân sự rà soát quy định hiện hành).
Thông báo: nhân viên báo Trưởng phòng và Phòng Nhân sự trước 09:00 ngày nghỉ [*], qua [email/chat/hệ thống].
Hồ sơ: giấy ra viện, giấy chứng nhận nghỉ việc hưởng BHXH hoặc đơn thuốc; nộp cho Phòng Nhân sự trong vòng 5 ngày làm việc [*] sau khi đi làm lại.
Nghỉ ốm 1 đến 2 ngày ngắn không có giấy tờ có thể được trừ vào phép năm nếu nhân viên đồng ý và được Trưởng phòng duyệt [*].', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":4,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 4. Nghỉ ốm (hưởng bảo hiểm xã hội)","chunk_id":"HR-LEA-001-article-04"}'::jsonb),
  ('HR-LEA-001-article-05', 'Điều 5. Nghỉ việc riêng có lương
Theo Điều 115 Bộ luật Lao động 2019, nhân viên được nghỉ hưởng nguyên lương khi:
Bản thân kết hôn: 3 ngày.
Con đẻ, con nuôi kết hôn: 1 ngày.
Cha mẹ đẻ, cha mẹ nuôi (kể cả bên vợ hoặc bên chồng) chết; vợ hoặc chồng chết; con đẻ, con nuôi chết: 3 ngày.
Các trường hợp nghỉ việc riêng khác (ví dụ ông bà, anh chị em ruột chết hoặc kết hôn) được nghỉ theo quy định pháp luật, nghỉ không lương 1 ngày theo Bộ luật Lao động và phải báo cho Công ty biết. Nhân viên báo trước và nộp giấy tờ chứng minh (giấy đăng ký kết hôn, giấy báo tử hoặc tương đương) khi Phòng Nhân sự yêu cầu.', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":5,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 5. Nghỉ việc riêng có lương","chunk_id":"HR-LEA-001-article-05"}'::jsonb),
  ('HR-LEA-001-article-06', 'Điều 6. Nghỉ không lương
Nghỉ không lương áp dụng khi nhân viên còn phép năm nhưng có nhu cầu nghỉ thêm, hoặc đã hết phép.
Phải có sự đồng ý của Trưởng phòng và Phòng Nhân sự. Nghỉ từ 3 ngày liên tiếp trở lên cần Giám đốc phê duyệt [*].
Thời gian nghỉ không lương không được trả lương, không tính phép năm cho những ngày đó. Ngày nghỉ không lương ký hiệu KL trên bảng công.', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":6,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 6. Nghỉ không lương","chunk_id":"HR-LEA-001-article-06"}'::jsonb),
  ('HR-LEA-001-article-07', 'Điều 7. Nghỉ thai sản
Lao động nữ được nghỉ thai sản 6 tháng (nếu sinh đôi trở lên, từ con thứ hai mỗi con được nghỉ thêm 1 tháng). Thời gian nghỉ được hưởng chế độ thai sản từ quỹ BHXH (Căn cứ: Điều 139 Bộ luật Lao động 2019 và Luật BHXH).
Lao động nam có vợ sinh con được nghỉ hưởng BHXH 5 ngày (sinh thường), 7 ngày (sinh con dưới 32 tuần hoặc sinh mổ), 10 ngày (sinh đôi), thêm 3 ngày cho mỗi con từ con thứ hai trở lên, 14 ngày (sinh đôi trở lên phải mổ), các ngày này có thể thay đổi theo luật BHXH hiện hành. Phòng Nhân sự hướng dẫn hồ sơ cụ thể.
Nhân viên nữ đang nuôi con dưới 12 tháng tuổi được nghỉ 60 phút mỗi ngày trong thời gian làm việc mà vẫn hưởng nguyên lương; nữ đến kỳ kinh nguyệt được nghỉ 30 phút mỗi ngày (Căn cứ: Điều 137 Bộ luật Lao động 2019).', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":7,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 7. Nghỉ thai sản","chunk_id":"HR-LEA-001-article-07"}'::jsonb),
  ('HR-LEA-001-article-08', 'Điều 8. Quy trình xin nghỉ và phê duyệt
Nhân viên tạo đơn nghỉ trên hệ thống HR Attendance, ghi rõ loại nghỉ, ngày bắt đầu/kết thúc, lý do và người bàn giao công việc.
Trưởng phòng xem xét, phê duyệt hoặc từ chối trong vòng 2 ngày làm việc [*] và ghi lý do nếu từ chối.
Phòng Nhân sự kiểm tra số ngày phép còn lại, hồ sơ và xác nhận lần cuối.
Nghỉ từ 5 ngày liên tiếp trở lên cần Giám đốc phê duyệt [*].
Trưởng phòng nghỉ thì đơn do Giám đốc phê duyệt.
Thời hạn gửi đơn trước ngày nghỉ (đề xuất) [*]:
Nghỉ 1–2 ngày: trước ít nhất 1 ngày làm việc.
Nghỉ 3–5 ngày: trước ít nhất 3 ngày làm việc.
Nghỉ trên 5 ngày: trước ít nhất 5 ngày làm việc.
Nghỉ đột xuất (ốm, việc gia đình khẩn cấp): báo Trưởng phòng trước 09:00 sáng cùng ngày và bổ sung đơn trên hệ thống trong vòng 2 ngày làm việc sau khi đi làm lại.
Mỗi năm, Công ty có quyền quy định lịch nghỉ phép năm sau khi tham khảo ý kiến người lao động và phải thông báo trước ít nhất 1 tháng (Căn cứ: Điều 113 Bộ luật Lao động 2019).', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":8,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 8. Quy trình xin nghỉ và phê duyệt","chunk_id":"HR-LEA-001-article-08"}'::jsonb),
  ('HR-LEA-001-article-09', 'Điều 9. Hủy hoặc thay đổi đơn nghỉ
Nhân viên có thể hủy hoặc điều chỉnh đơn nghỉ trên hệ thống trước thời điểm nghỉ bắt đầu. Sau đó cần Trưởng phòng và Phòng Nhân sự đồng ý. Công ty có thể yêu cầu nhân viên đi làm lại trong trường hợp khẩn cấp và sẽ bồi hoàn ngày phép tương ứng [*].', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":9,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 9. Hủy hoặc thay đổi đơn nghỉ","chunk_id":"HR-LEA-001-article-09"}'::jsonb),
  ('HR-LEA-001-article-10', 'Điều 10. Nghỉ không phép
Nghỉ mà không có đơn được duyệt và không có lý do chính đáng được coi là nghỉ không phép (ký hiệu K): không được trả lương ngày đó và bị xử lý theo Nội quy lao động. Tự ý bỏ việc 5 ngày cộng dồn trong 1 tháng hoặc 20 ngày cộng dồn trong 1 năm có thể bị sa thải. Hệ thống ghi nhận qua cảnh báo R5.
Đơn vị ban hành: Phòng Nhân sự Người phê duyệt: Giám đốc [TÊN CÔNG TY] Ngày hiệu lực: [ngày/tháng/năm]', '{"document_id":"HR-LEA-001","document_title":"QUY ĐỊNH NGHỈ PHÉP","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":10,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 10. Nghỉ không phép","chunk_id":"HR-LEA-001-article-10"}'::jsonb),
  ('HR-ALR-001-introduction', 'QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8
Mã tài liệu: HR-ALR-001 · Phiên bản: 1.0 (DỰ THẢO) · Đơn vị ban hành: Phòng Nhân sự · Ngày hiệu lực: [ngày/tháng/năm]
Phạm vi áp dụng: Hệ thống HR Attendance Copilot tại [TÊN CÔNG TY].
QUAN TRỌNG: Đây là bản dự thảo. Định nghĩa 8 cảnh báo R1–R8 dưới đây là đề xuất dựa trên các quy định chấm công điển hình. Phải đối chiếu với logic R1–R8 đang chạy trong source code hiện tại và để Phòng Nhân sự xác nhận trước khi đưa vào RAG. Nếu mã R1–R8 trong code khác bản này, lấy code làm chuẩn và sửa tài liệu. Nội dung có dấu [*] là giá trị đề xuất cần xác nhận. Không tự điền số liệu khi chưa được Công ty xác nhận.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"introduction","article":null,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","chunk_id":"HR-ALR-001-introduction"}'::jsonb),
  ('HR-ALR-001-article-01', 'Điều 1. Mục đích và nguyên tắc
Hệ thống tự động phát hiện 8 loại bất thường trong dữ liệu chấm công (R1 đến R8) để hỗ trợ Trưởng phòng và Phòng Nhân sự theo dõi. Cảnh báo chỉ là tín hiệu cần xem xét, không phải kết luận vi phạm và không tự động dẫn đến kỷ luật. Mọi hình thức kỷ luật phải theo Nội quy lao động (HR-POL-001) và quy trình xử lý kỷ luật theo Bộ luật Lao động 2019, có con người xem xét và quyết định.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":1,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 1. Mục đích và nguyên tắc","chunk_id":"HR-ALR-001-article-01"}'::jsonb),
  ('HR-ALR-001-article-02', 'Điều 2. Danh sách nhanh cảnh báo R1–R8
R1: Đi muộn.
R2: Về sớm.
R3: Thiếu check-in hoặc check-out (quên chấm công).
R4: Không đủ số giờ làm trong ngày.
R5: Vắng mặt không phép.
R6: Đi muộn/về sớm lặp lại trong tháng.
R7: Làm thêm giờ vượt giới hạn hoặc chưa được duyệt.
R8: Dữ liệu chấm công bất thường, nghi ngờ gian lận.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":2,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 2. Danh sách nhanh cảnh báo R1–R8","chunk_id":"HR-ALR-001-article-02"}'::jsonb),
  ('HR-ALR-001-article-03', 'Điều 3. Mức độ nghiêm trọng
Thấp: chỉ cần theo dõi, nhắc nhở, nhân viên bổ sung thông tin.
Trung bình: Trưởng phòng trao đổi và xác nhận nguyên nhân.
Cao: Phòng Nhân sự vào cuộc, nhân viên phải giải trình bằng văn bản.
Nghiêm trọng: chuyển Phòng Nhân sự và Ban điều hành, có thể khởi động xử lý kỷ luật theo quy trình.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":3,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 3. Mức độ nghiêm trọng","chunk_id":"HR-ALR-001-article-03"}'::jsonb),
  ('HR-ALR-001-article-04', 'Điều 4. R1 – Đi muộn
Ý nghĩa: nhân viên check-in sau giờ bắt đầu ca.
Điều kiện phát sinh: check-in sau 08:10 (08:00 cộng 10 phút ân hạn) và không có đơn nghỉ nửa ngày/xin đi muộn được duyệt [*].
Mức độ: Thấp nếu đi muộn dưới 30 phút; Trung bình nếu từ 30 phút trở lên [*].
Người xử lý: nhân viên giải trình; Trưởng phòng xác nhận.
Hạn xử lý: 2 ngày làm việc kể từ khi cảnh báo phát sinh [*].
Cách xử lý: nhân viên gửi giải trình trên hệ thống; nếu lý do hợp lý thì đóng cảnh báo, nếu không thì ghi nhận vi phạm và tính vào R6.
Trường hợp miễn trừ: có đơn nghỉ nửa ngày, công tác, làm việc ngoài được duyệt; thiết bị chấm công hoặc hệ thống lỗi đã được Phòng Nhân sự xác nhận; thiên tai, dịch bệnh, sự cố giao thông nghiêm trọng có thông báo chung của Công ty.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":4,"chapter":null,"rule_code":"R1","has_proposed_values":true,"title":"Điều 4. R1 – Đi muộn","chunk_id":"HR-ALR-001-article-04"}'::jsonb),
  ('HR-ALR-001-article-05', 'Điều 5. R2 – Về sớm
Ý nghĩa: nhân viên check-out trước giờ kết thúc ca mà không có phép.
Điều kiện phát sinh: check-out trước 17:00 và không có đơn nghỉ nửa ngày/xin về sớm được duyệt.
Mức độ: Thấp nếu về sớm dưới 30 phút; Trung bình nếu từ 30 phút trở lên [*].
Người xử lý: nhân viên giải trình; Trưởng phòng xác nhận.
Hạn xử lý: 2 ngày làm việc [*].
Cách xử lý: tương tự R1; ghi nhận vào tần suất vi phạm R6.
Trường hợp miễn trừ: như R1; thêm trường hợp trưởng phòng giao việc phải rời đi sớm có ghi nhận trên hệ thống; nhân viên nữ đang nuôi con dưới 12 tháng hoặc đang đến kỳ kinh nguyệt được nghỉ trong giờ làm theo quy định pháp luật.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":5,"chapter":null,"rule_code":"R2","has_proposed_values":true,"title":"Điều 5. R2 – Về sớm","chunk_id":"HR-ALR-001-article-05"}'::jsonb),
  ('HR-ALR-001-article-06', 'Điều 6. R3 – Thiếu check-in hoặc check-out (quên chấm công)
Ý nghĩa: ngày làm việc chỉ có một lần chấm công, hoặc nhân viên có mặt nhưng không có dữ liệu.
Điều kiện phát sinh: cuối ngày chỉ có check-in hoặc chỉ có check-out, và không có đơn nghỉ/công tác được duyệt.
Mức độ: Thấp (tối đa 3 lần/tháng); Trung bình (từ lần thứ 4 trong tháng) [*].
Người xử lý: nhân viên gửi yêu cầu bổ sung công; Trưởng phòng xác nhận; Phòng Nhân sự duyệt.
Hạn xử lý: nhân viên gửi yêu cầu trong 3 ngày làm việc; Phòng Nhân sự duyệt trước ngày chốt công [*].
Cách xử lý: theo Điều 4 Quy chế chấm công (HR-ATT-001).
Trường hợp miễn trừ: thiết bị chấm công hoặc hệ thống lỗi đã được Phòng Nhân sự xác nhận; ngày công tác/làm việc ngoài có đơn duyệt.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":6,"chapter":null,"rule_code":"R3","has_proposed_values":true,"title":"Điều 6. R3 – Thiếu check-in hoặc check-out (quên chấm công)","chunk_id":"HR-ALR-001-article-06"}'::jsonb),
  ('HR-ALR-001-article-07', 'Điều 7. R4 – Không đủ số giờ làm trong ngày
Ý nghĩa: có đủ check-in và check-out nhưng tổng giờ làm thực tế dưới 8 giờ.
Điều kiện phát sinh: (giờ check-out − giờ check-in − thời gian nghỉ trưa) < 8 giờ và phần thiếu chưa có đơn phê duyệt.
Mức độ: Thấp (thiếu dưới 1 giờ); Trung bình (thiếu từ 1 giờ đến dưới 4 giờ); Cao (thiếu từ 4 giờ trở lên, tức chỉ làm nửa ngày) [*].
Người xử lý: Trưởng phòng xác nhận lý do; Phòng Nhân sự quy đổi công.
Hạn xử lý: trước ngày chốt công.
Cách xử lý: nhân viên bù giờ (nếu được Trưởng phòng đồng ý), tạo đơn nghỉ bù phần thiếu hoặc chấp nhận tính thiếu công.
Trường hợp miễn trừ: có đơn nghỉ nửa ngày, đơn ra ngoài giờ được duyệt; ngày được Giám đốc cho phép nghỉ sớm toàn công ty.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":7,"chapter":null,"rule_code":"R4","has_proposed_values":true,"title":"Điều 7. R4 – Không đủ số giờ làm trong ngày","chunk_id":"HR-ALR-001-article-07"}'::jsonb),
  ('HR-ALR-001-article-08', 'Điều 8. R5 – Vắng mặt không phép
Ý nghĩa: ngày làm việc không có dữ liệu chấm công, không có đơn nghỉ và không có lý do được duyệt.
Điều kiện phát sinh: không có check-in và check-out, không có đơn nghỉ, công tác hay yêu cầu bổ sung công được duyệt trong ngày làm việc.
Mức độ: Cao (1–2 ngày); Nghiêm trọng (3 ngày liên tiếp trở lên, hoặc từ 3 ngày cộng dồn trong tháng) [*]. Khi đạt 5 ngày cộng dồn trong 30 ngày hoặc 20 ngày cộng dồn trong 365 ngày, Phòng Nhân sự phải báo Ban điều hành vì đây là căn cứ có thể áp dụng hình thức sa thải (Căn cứ: Điều 125 Bộ luật Lao động 2019).
Người xử lý: Trưởng phòng liên hệ nhân viên ngay trong ngày vắng; Phòng Nhân sự xác minh; Ban điều hành quyết định khi mức Nghiêm trọng.
Hạn xử lý: Trưởng phòng liên hệ trong ngày; Phòng Nhân sự xác minh trong 2 ngày làm việc [*].
Cách xử lý: xác minh lý do; nếu có lý do chính đáng (ốm đột xuất, tai nạn) thì cho bổ sung đơn; nếu không, ghi nhận nghỉ không phép và xử lý theo Nội quy lao động.
Trường hợp miễn trừ: ốm đau, tai nạn, thiên tai, cách ly y tế, việc gia đình khẩn cấp có bằng chứng; đơn được bổ sung hợp lệ sau đó.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":8,"chapter":null,"rule_code":"R5","has_proposed_values":true,"title":"Điều 8. R5 – Vắng mặt không phép","chunk_id":"HR-ALR-001-article-08"}'::jsonb),
  ('HR-ALR-001-article-09', 'Điều 9. R6 – Đi muộn/về sớm lặp lại trong tháng
Ý nghĩa: nhân viên vi phạm giờ giấc nhiều lần trong cùng một tháng.
Điều kiện phát sinh: tổng số lần R1 và R2 chưa được miễn trừ từ 3 lần trở lên trong 1 tháng dương lịch [*].
Mức độ: Trung bình (3–4 lần); Cao (từ 5 lần trở lên) [*].
Người xử lý: Trưởng phòng nhắc nhở và đề xuất; Phòng Nhân sự xem xét hình thức xử lý theo Nội quy lao động.
Hạn xử lý: trước ngày chốt công của tháng [*].
Cách xử lý: Trưởng phòng trao đổi trực tiếp với nhân viên; ghi nhận biên bản nhắc nhở; từ mức Cao Phòng Nhân sự đề xuất khiển trách theo Nội quy lao động.
Trường hợp miễn trừ: các lần R1/R2 đã được đóng vì có lý do hợp lệ không được đếm; nhân viên đang điều trị bệnh có xác nhận hoặc thuộc nhóm được pháp luật bảo vệ (mang thai, nuôi con dưới 12 tháng).', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":9,"chapter":null,"rule_code":"R6","has_proposed_values":true,"title":"Điều 9. R6 – Đi muộn/về sớm lặp lại trong tháng","chunk_id":"HR-ALR-001-article-09"}'::jsonb),
  ('HR-ALR-001-article-10', 'Điều 10. R7 – Làm thêm giờ vượt giới hạn hoặc chưa được duyệt
Ý nghĩa: giờ làm thêm vượt mức luật định hoặc làm thêm mà chưa được phê duyệt.
Điều kiện phát sinh (một trong các điều kiện):
có check-out sau giờ kết thúc ca nhưng không có đơn tăng ca được duyệt;
làm thêm trên 4 giờ trong ngày thường (vượt 50% số giờ làm bình thường 8 giờ/ngày);
tổng giờ làm thêm vượt 40 giờ/tháng hoặc 200 giờ/năm (Căn cứ: Điều 107 Bộ luật Lao động 2019);
cảnh báo sớm khi đạt 80% giới hạn, tức 32 giờ/tháng hoặc 160 giờ/năm [*].
Mức độ: Trung bình (cảnh báo sớm 80% hoặc tăng ca chưa duyệt đột xuất); Cao (tăng ca chưa duyệt lặp lại); Nghiêm trọng (vượt giới hạn luật định) [*].
Người xử lý: Trưởng phòng điều chỉnh phân công; Phòng Nhân sự kiểm tra; Ban điều hành quyết định khi vượt giới hạn luật.
Hạn xử lý: trong 1 ngày làm việc khi vượt giới hạn luật; các mức còn lại trong 3 ngày làm việc [*].
Cách xử lý: dừng phân công tăng ca cho nhân viên đó cho đến khi xem xét xong; nếu là làm thêm chưa duyệt mà Công ty thực sự sử dụng lao động, vẫn phải trả đủ lương làm thêm giờ theo luật và xử lý trách nhiệm người quản lý đã giao việc.
Trường hợp miễn trừ: có đơn tăng ca được duyệt trong giới hạn; các trường hợp đặc biệt được pháp luật cho phép (ứng phó thiên tai, dịch bệnh, khắc phục sự cố đối với tài sản) theo Điều 108 Bộ luật Lao động 2019 và có thông báo của Ban điều hành.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":10,"chapter":null,"rule_code":"R7","has_proposed_values":true,"title":"Điều 10. R7 – Làm thêm giờ vượt giới hạn hoặc chưa được duyệt","chunk_id":"HR-ALR-001-article-10"}'::jsonb),
  ('HR-ALR-001-article-11', 'Điều 11. R8 – Dữ liệu chấm công bất thường, nghi ngờ gian lận
Ý nghĩa: dữ liệu chấm công có dấu hiệu không đáng tin cậy hoặc chấm công hộ.
Điều kiện phát sinh (một trong các điều kiện):
độ tin cậy nhận diện khuôn mặt thấp hoặc khuôn mặt không khớp hồ sơ;
cùng một nhân viên chấm công ở hai thiết bị/địa điểm khác nhau trong thời gian quá ngắn;
check-in/check-out lúc giờ bất thường (ví dụ ngoài khung 05:00–23:00) [*];
phát hiện dấu hiệu dùng ảnh, video hoặc khuôn mặt giả để đánh lừa hệ thống;
nhiều lần chấm công thất bại liên tiếp rồi thành công.
Mức độ: Cao (dấu hiệu bất thường chưa chắc chắn); Nghiêm trọng (có bằng chứng chấm công hộ hoặc giả mạo) [*].
Người xử lý: Phòng Nhân sự xác minh (không phải Trưởng phòng); Ban điều hành quyết định khi mức Nghiêm trọng.
Hạn xử lý: xác minh trong 2 ngày làm việc [*].
Cách xử lý: Phòng Nhân sự xem lại dữ liệu gốc, trao đổi với nhân viên, không kết luận khi chưa đủ bằng chứng; nếu xác định gian lận thì xử lý theo Nội quy lao động và quy trình kỷ luật.
Trường hợp miễn trừ: lỗi nhận diện do ánh sáng, khẩu trang, kính, thay đổi ngoại hình (cắt tóc, để râu) có xác nhận của nhân viên và Phòng Nhân sự; thiết bị lỗi; nhân viên mới chưa đăng ký khuôn mặt đầy đủ.', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":11,"chapter":null,"rule_code":"R8","has_proposed_values":true,"title":"Điều 11. R8 – Dữ liệu chấm công bất thường, nghi ngờ gian lận","chunk_id":"HR-ALR-001-article-11"}'::jsonb),
  ('HR-ALR-001-article-12', 'Điều 12. Miễn trừ chung cho mọi cảnh báo
Ngày nghỉ lễ, Tết, ngày nghỉ hằng tuần và ngày nghỉ có đơn được duyệt.
Ngày Giám đốc thông báo cho toàn Công ty nghỉ, nghỉ sớm hoặc đi muộn do thời tiết, sự cố chung.
Thời gian hệ thống chấm công ngừng hoạt động hoặc lỗi kỹ thuật có ghi nhận của bộ phận IT.
Nhân viên đang nghỉ thai sản, nghỉ ốm theo BHXH (không tạo cảnh báo cho những ngày này).', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":12,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 12. Miễn trừ chung cho mọi cảnh báo","chunk_id":"HR-ALR-001-article-12"}'::jsonb),
  ('HR-ALR-001-article-13', 'Điều 13. Quy trình xử lý cảnh báo chung
Hệ thống tạo cảnh báo vào cuối mỗi ngày làm việc và gửi thông báo cho nhân viên liên quan [*].
Nhân viên xem cảnh báo và gửi giải trình hoặc yêu cầu bổ sung công trên hệ thống.
Trưởng phòng xác nhận hoặc từ chối giải trình.
Phòng Nhân sự kiểm tra các cảnh báo mức Cao và Nghiêm trọng, đóng hoặc leo thang.
Ban điều hành quyết định các trường hợp Nghiêm trọng và phê duyệt xử lý kỷ luật nếu có.
Mọi thay đổi trạng thái cảnh báo được lưu lịch sử (người, thời gian, lý do).', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":13,"chapter":null,"rule_code":null,"has_proposed_values":true,"title":"Điều 13. Quy trình xử lý cảnh báo chung","chunk_id":"HR-ALR-001-article-13"}'::jsonb),
  ('HR-ALR-001-article-14', 'Điều 14. Những điều AI không được làm
Không kết luận nhân viên vi phạm kỷ luật hoặc gian lận. Chỉ giải thích cảnh báo và hướng dẫn quy trình.
Không tự quyết định duyệt/từ chối giải trình, đóng cảnh báo hay mức kỷ luật.
Không tiết lộ thông tin cảnh báo của nhân viên này cho người không có quyền xem (chỉ nhân viên đó, Trưởng phòng trực tiếp, Phòng Nhân sự và Ban điều hành).
Không trả lời số liệu khi tài liệu chưa được Công ty xác nhận; nói rõ cần hỏi Phòng Nhân sự.
Đơn vị ban hành: Phòng Nhân sự Người phê duyệt: Giám đốc [TÊN CÔNG TY] Ngày hiệu lực: [ngày/tháng/năm]', '{"document_id":"HR-ALR-001","document_title":"QUY TẮC CẢNH BÁO CHẤM CÔNG R1–R8","document_version":"1.0","document_status":"DỰ THẢO","source_file":"BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx","source_sha256":"afcc092799f777169d03d409c475ac5367de32b70eff024183b7ddcf88d2c7f2","kind":"article","article":14,"chapter":null,"rule_code":null,"has_proposed_values":false,"title":"Điều 14. Những điều AI không được làm","chunk_id":"HR-ALR-001-article-14"}'::jsonb)
on conflict (chunk_id) do update set
  embedding = case when hr_attendance_copilot_documents.content = excluded.content then hr_attendance_copilot_documents.embedding else null end,
  content = excluded.content,
  metadata = excluded.metadata;

-- 4. Search function for a server-side RAG application.
create or replace function public.match_hr_attendance_copilot_documents(
  query_embedding vector(768),
  match_threshold double precision default 0,
  match_count integer default 5,
  filter_metadata jsonb default '{}'::jsonb
)
returns table (
  id bigint,
  content text,
  metadata jsonb,
  similarity double precision
)
language sql stable security invoker
set search_path = public, extensions
as $$
  select d.id, d.content, d.metadata,
         1 - (d.embedding <=> query_embedding) as similarity
  from public.hr_attendance_copilot_documents as d
  where d.embedding is not null
    and d.metadata @> filter_metadata
    and 1 - (d.embedding <=> query_embedding) >= match_threshold
  order by d.embedding <=> query_embedding
  limit least(greatest(match_count, 1), 50);
$$;

revoke all on function public.match_hr_attendance_copilot_documents(
  vector, double precision, integer, jsonb
) from public, anon, authenticated;
grant execute on function public.match_hr_attendance_copilot_documents(
  vector, double precision, integer, jsonb
) to service_role;

commit;

-- Expected: total_chunks=60. embedded_chunks=0 until an embedding job runs.
select count(*) as total_chunks, count(embedding) as embedded_chunks
from public.hr_attendance_copilot_documents
where metadata->>'source_file' =
  'BỘ TÀI LIỆU QUY ĐỊNH NHÂN SỰ - HR ATTENDANCE COPILOT.docx';
