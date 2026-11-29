# Kế hoạch kiểm thử và nghiệm thu tích hợp Face Recognition

**Trạng thái:** test case và ngưỡng **đề xuất**, chưa có kết quả chạy. Chỉ dùng ảnh/dữ liệu có đồng ý trên môi trường thử; CI dùng embedding/frame tổng hợp. Đối chiếu schema Supabase live là điều kiện trước migration.

## 1. Điều kiện chung

- Môi trường PostgreSQL thử có schema và quyền tương đương production; lưu phiên bản migration, model, checksum, threshold, liveness adapter, camera, CPU/RAM, số worker, timezone công ty và bộ dữ liệu thử trong biên bản.
- Chạy lại regression backend/frontend HR hiện có; mọi API attendance/leave/import/HR adjustment giữ hợp đồng và kết quả trước tích hợp.
- Bộ dữ liệu hiệu chuẩn và bộ nghiệm thu tách người, ảnh/phiên và thời điểm chụp để tránh học thuộc; có ít nhất hai điều kiện sáng và hai loại camera. Mọi mẫu dùng theo consent được ghi nhận.
- Các gate định lượng ở mục 4 là **mục tiêu đề xuất cần phê duyệt trước khi đo**, không phải chất lượng đã đạt. Không chọn threshold chỉ dựa trên bộ nghiệm thu.

## 2. Test case chức năng

| ID | Tình huống | Kết quả mong đợi |
| --- | --- | --- |
| E01 | Employee consent đúng phiên bản; HR enroll 3–4 frame một người, đủ chất lượng | Một profile active gắn đúng employee/consent/model metadata; ciphertext giải mã được bởi backend; không lưu ảnh thô. |
| E02 | Không consent, consent withdrawn, employee/account inactive | Từ chối enroll/match/punch; không có profile active mới. |
| E03 | Không mặt, nhiều mặt, ảnh quá lớn/sai MIME/thiếu sáng, embedding sai chiều | Lỗi đầu vào ổn định; không có attendance; log không chứa ảnh/embedding. |
| E04 | Enroll khuôn mặt trùng với hồ sơ active khác | Từ chối hoặc chuyển review HR; không tự gán sang nhân viên mới. |
| E05 | Re-enroll có consent hợp lệ và lý do, gồm thay model/checksum | Profile mới thay thế nguyên tử; hồ sơ cũ không match; audit và rollback khi DB lỗi. |
| E06 | Withdrawal sau enroll, withdrawal đồng thời với punch | Không có punch mới sau thời điểm withdrawal commit; profile inactive; ciphertext xử lý theo lịch xóa đã duyệt. |
| M01 | Người đã đăng ký, model tương thích, đủ chất lượng | Detection một mặt, matching đúng với best score/margin đủ điều kiện; chỉ trả thông tin tối thiểu cho actor hợp lệ. |
| M02 | Người chưa đăng ký hoặc score dưới ngưỡng | `unrecognized`; không suy đoán tên, không ghi công. |
| M03 | Best và second-best sát nhau/nhận diện nhầm trong tập thử | `ambiguous` hoặc bị chặn; không tự chọn best khi margin không đạt. Bất kỳ false accept nào phải được điều tra trước phát hành. |
| M04 | Nhiều người trong frame hoặc đổi camera/ánh sáng | Từ chối frame nhiều mặt; UI đổi camera và giải phóng stream cũ; chất lượng đo riêng từng cấu hình. |
| L01 | Ảnh in, ảnh trên điện thoại, video phát lại, luồng frame cũ | Liveness không chấp nhận theo kịch bản đã định; không punch. Ghi số liệu theo từng loại tấn công. |
| L02 | Liveness service lỗi, timeout, trả trạng thái `not_checked`/`error` | Fail closed: không punch production; fallback HR có thể tiếp nhận chứng từ. |

## 3. Test case attendance, dữ liệu và bảo mật

| ID | Tình huống | Kết quả mong đợi |
| --- | --- | --- |
| A01 | Check-in lần đầu ngày làm việc, không có row | Một row `present`, `source=face_kiosk`, giờ server đúng work_date; một scan log success và một event link. |
| A02 | Check-in trùng, kể cả hai thiết bị đồng thời | Không đổi giờ đầu; request khác key nhận 409; không có row/event thành công thứ hai. |
| A03 | Check-out hợp lệ sau check-in face | Chỉ cập nhật `check_out` trên row gốc, một scan log/event cho lần ra. |
| A04 | Check-out chưa check-in, check-out trùng, check-out trước check-in | 409, không tạo/chỉnh row; thất bại có log tối thiểu nếu DB hoạt động. |
| A05 | Approved leave, holiday, weekend, `absent`/`on_leave`/`holiday`/`weekend` đã tồn tại | 409; không ghi đè. HR xử lý qua quy trình ngoại lệ được duyệt. |
| A06 | Employee/account bị vô hiệu, consent rút, model mismatch, liveness fail | Không ghi attendance, kể cả khi có JWT cũ hoặc preview thành công trước đó. |
| A07 | Row đã được HR chỉnh thành `source=hr_adjusted` hoặc import/manual | 409; không sửa giờ công hoặc source đã được HR xác nhận. |
| A08 | Hai worker/thiết bị cùng punch một employee/day, hoặc face và leave/import cùng ghi | Không nhân đôi `(employee_id,work_date)`; không mất quyết định leave/import; xung đột được trả rõ; không có orphan event/log success. |
| A09 | Timeout sau commit, frontend retry **cùng key và cùng action/actor/device** | Trả lại kết quả đã commit, không suy luận/ghi attendance lần hai. Cùng key nhưng action/device khác → 409. |
| A10 | Database lỗi trước commit, lỗi khi ghi log/event/attendance | Rollback toàn bộ phần success; không có event success mồ côi. Retry được phép; lỗi DB không bị trả như “đã chấm công”. |
| A11 | Restart backend giữa request, chạy nhiều worker | Bản ghi đã commit vẫn tra được bằng key; không phụ thuộc grant/cooldown RAM; pending không làm kẹt vĩnh viễn. |
| T01 | Giờ sát nửa đêm, timezone policy, check-out sang ngày sau/ca qua đêm | Pha đầu xử lý đúng ngày trong phạm vi đã hỗ trợ; trường hợp ngoài phạm vi bị chặn rõ, không ghi sang sai ngày. |
| S01 | Ma trận 5 role, permission bị thu hồi, manager truy cập người ngoài phòng, admin chỉ kiosk | Backend trả 403/404 phù hợp; không lộ trạng thái sinh trắc học ngoài scope; UI guard khớp backend. |
| S02 | RLS/grants với `anon`, `authenticated`, role backend; AI SQL guard | Không đọc được embedding/scan log từ role không được phép; role backend chỉ có quyền dự kiến; AI SQL không truy vấn bảng face mới. |
| S03 | Key rotation, key cũ bị thu hồi, ciphertext sai/tamper | Đọc theo key version được phép; rotation có thể kiểm tra/khôi phục; ciphertext lỗi không dẫn đến match hoặc lộ plaintext. |
| S04 | Rate limit, frame vượt kích thước, request hàng loạt, log/tracing | Bị giới hạn từ edge/backend dùng chung; không lưu frame, embedding, key hoặc thông tin quá mức trong log. |
| D01 | Migration trên DB thử, chạy lại, rollback được review | Cấu trúc mới đúng; chạy lặp không đổi dữ liệu; rollback không xóa attendance/face data đã tồn tại. |
| F01 | Webcam hỏng, không nhận diện, liveness fail, mất mạng/backend | UI chỉ dẫn quy trình ghi nhận ngoại lệ; HR dùng import để tạo row hoặc PATCH row sẵn có sau đối soát; không báo chấm công thành công khi chưa commit. |

## 4. Gate nghiệm thu đo được (đề xuất)

| Gate | Tiêu chí trước khi bật production |
| --- | --- |
| Bảo mật/quyền | 100% ca S01–S04 và L02 đạt; 0 trường hợp role không hợp lệ đọc/ghi biometrics hoặc attendance trong tập test; mọi phát hiện mức Critical/High được xử lý và retest. |
| Tính toàn vẹn | 100% ca A01–A11, D01 đạt trên PostgreSQL nhiều worker; 0 row trùng, 0 event success mồ côi, 0 ghi đè im lặng trong stress test ít nhất 1.000 request có retry/race. |
| Nhận diện | Đề xuất kiểm ít nhất 1.000 lượt genuine và 10.000 lượt impostor độc lập với bộ hiệu chuẩn; mục tiêu FAR ≤ 0,1%, FRR ≤ 3% ở threshold/margin đã khóa. Báo khoảng tin cậy và tách kết quả theo camera/ánh sáng; nếu tập không đại diện thì chưa đạt gate. |
| Liveness | Ít nhất 100 thử ảnh in và 100 thử phát lại video/màn hình trên thiết bị pilot, ghi tỷ lệ lọt qua theo từng loại; mục tiêu **0 punch được chấp nhận** trong bộ tấn công này. Kết quả này chỉ chứng minh trong phạm vi thử, không phải tuyên bố chống giả mạo tuyệt đối. |
| Hiệu suất | Trên cấu hình máy production/pilot được ghi rõ: đề xuất p95 ≤ 3 giây/request punch ở tải đồng thời 2, RAM thêm ≤ 2 GiB/worker; không làm tăng p95 API attendance/leave hiện có quá 10% trong cùng kịch bản tải. Chốt lại ngân sách theo phần cứng trước test. |
| Vận hành | 100% kịch bản F01 có chứng từ/đường xử lý HR và đối soát được; restart/mất mạng không làm UI xác nhận sai; kill switch vô hiệu punch mới nhưng GET/PATCH attendance cũ vẫn hoạt động. |

Nếu một gate không đạt, giữ feature flag punch production **tắt**, điều chỉnh thiết kế và chạy lại phép thử liên quan. Không dùng số liệu FaceFlow demo để tuyên bố đã nghiệm thu HR.
