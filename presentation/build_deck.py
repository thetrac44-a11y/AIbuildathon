"""Build the editable Vietnamese competition deck. Run with python-pptx installed."""
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt


OUT = Path(__file__).with_name('HR_Attendance_Copilot_Demo.pptx')
prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]
NAVY = RGBColor(10, 31, 44)
NAVY2 = RGBColor(15, 47, 60)
MINT = RGBColor(89, 223, 189)
WHITE = RGBColor(246, 250, 251)
MUTED = RGBColor(171, 193, 199)
AMBER = RGBColor(255, 199, 104)
RED = RGBColor(255, 135, 133)


def shape(slide, x, y, w, h, fill=NAVY2, radius=True):
    item = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
                                  Inches(x), Inches(y), Inches(w), Inches(h))
    item.fill.solid()
    item.fill.fore_color.rgb = fill
    item.line.fill.background()
    return item


def text(slide, value, x, y, w, h, size=22, color=WHITE, bold=False, align=None):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = box.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = frame.margin_right = Inches(.03)
    frame.margin_top = frame.margin_bottom = Inches(.02)
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    for i, line in enumerate(value.split('\n')):
        p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        p.text = line
        p.font.name = 'Arial'
        p.font.size = Pt(size)
        p.font.bold = bold
        p.font.color.rgb = color
        if align is not None:
            p.alignment = align
        p.space_after = Pt(7)
    return box


def base(number, section, title, subtitle=None):
    slide = prs.slides.add_slide(BLANK)
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = NAVY
    shape(slide, .45, .43, .08, .43, MINT, False)
    text(slide, section.upper(), .68, .41, 8, .45, 11, MINT, True)
    text(slide, title, .62, 1.02, 12.1, .88, 31, WHITE, True)
    if subtitle:
        text(slide, subtitle, .65, 1.87, 12, .6, 14, MUTED)
    shape(slide, .65, 7.07, 11.7, .02, RGBColor(54, 90, 99), False)
    text(slide, 'HR ATTENDANCE COPILOT  •  DEMO DỰ THI', .65, 7.12, 8, .2, 8, MUTED)
    text(slide, f'{number:02d} / 08', 11.85, 7.11, .8, .22, 8, MUTED, align=PP_ALIGN.RIGHT)
    return slide


def card(slide, x, y, w, h, number, heading, body, accent=MINT):
    shape(slide, x, y, w, h)
    text(slide, number, x+.25, y+.24, .65, .4, 15, accent, True)
    text(slide, heading, x+.25, y+.72, w-.5, .55, 20, WHITE, True)
    text(slide, body, x+.25, y+1.38, w-.5, h-1.55, 14, MUTED)


# 1 — title
s = prs.slides.add_slide(BLANK)
s.background.fill.solid(); s.background.fill.fore_color.rgb = NAVY
shape(s, .68, .76, .11, 5.85, MINT, False)
text(s, 'GIẢI PHÁP DỰ THI', 1.1, .85, 7, .4, 14, MINT, True)
text(s, 'HR ATTENDANCE\nCOPILOT', 1.05, 1.52, 9.3, 2.3, 49, WHITE, True)
text(s, 'Chấm công khuôn mặt · quản trị công và phép · báo cáo có thể kiểm chứng', 1.1, 4.25, 9.5, 1.15, 22, MUTED)
shape(s, 9.8, 1.43, 2.48, 2.48, NAVY2)
text(s, 'FACE\n→ DATA\n→ ACTION', 10.15, 1.87, 1.86, 1.55, 19, MINT, True, PP_ALIGN.CENTER)
text(s, 'Prototype cho demo vòng trong', 1.1, 6.55, 8, .35, 13, WHITE)

# 2 — problem
s = base(2, 'Bài toán', 'Chấm công chỉ hữu ích khi số liệu đáng tin',
         'Một lượt quét cần nối được với quyết định nghiệp vụ và bằng chứng có thể kiểm tra.')
card(s, .7, 2.66, 3.8, 3.25, '01', 'Dữ liệu phân tán', 'Giờ vào/ra, đơn nghỉ, điều chỉnh và báo cáo dễ lệch nhau.')
card(s, 4.76, 2.66, 3.8, 3.25, '02', 'Ngoại lệ khó thấy', 'Quét trùng, thiếu giờ, đi muộn hay chấm công cuối tuần cần được rà soát.')
card(s, 8.82, 2.66, 3.8, 3.25, '03', 'Khó giải thích', 'HR cần biết nguồn dữ liệu, lịch sử thay đổi và lý do cảnh báo.')

# 3 — product
s = base(3, 'Giải pháp', 'Một dữ liệu, hai trải nghiệm',
         'HR Portal và kiosk dùng chung backend và database; kết quả quét đi thẳng vào nghiệp vụ.')
for x, title, body, accent in [
    (.7, 'HR PORTAL', 'Đăng ký có đồng ý\nCông · phép · cảnh báo\nBáo cáo · AI hỏi đáp', MINT),
    (4.77, 'FASTAPI + DATABASE', 'Phân quyền 5 vai trò\nQuy tắc chấm công\nAudit và dữ liệu dùng chung', AMBER),
    (8.84, 'FACE KIOSK', 'Webcam độc lập\nNhận diện + liveness\nGhi lượt quét và giờ công', MINT),
]:
    shape(s, x, 2.85, 3.76, 2.65)
    text(s, title, x+.22, 3.13, 3.32, .43, 19, accent, True)
    text(s, body, x+.22, 3.77, 3.32, 1.45, 17, WHITE)
text(s, '↔', 4.41, 3.83, .3, .4, 20, MINT, True)
text(s, '↔', 8.47, 3.83, .3, .4, 20, MINT, True)
text(s, 'SQLite cho demo local  •  Có đường tích hợp PostgreSQL / Supabase', .78, 6.12, 11.7, .45, 16, MUTED)

# 4 — enrollment & punch
s = base(4, 'Luồng chính', 'Từ đồng ý đến một bản ghi công',
         'Luồng trình diễn nên đi xuyên suốt, để ban giám khảo thấy dữ liệu được cập nhật.')
steps = [('1', 'HR đăng ký', 'Chọn nhân viên, ghi nhận đồng ý; chụp 3–6 ảnh.'),
         ('2', 'Kiosk quét', 'Webcam thu hình; backend kiểm tra chất lượng và đối chiếu.'),
         ('3', 'Áp quy tắc', 'Kiểm tra trạng thái công, nghỉ phép, quét trùng và độ tin cậy.'),
         ('4', 'Cập nhật', 'Ghi attendance và scan log; portal đọc cùng dữ liệu.')]
for i, (num, heading, body) in enumerate(steps):
    y = 2.45 + i * 1.05
    shape(s, .75, y, 11.85, .86)
    shape(s, .97, y+.16, .52, .52, MINT)
    text(s, num, 1.1, y+.23, .28, .22, 12, NAVY, True, PP_ALIGN.CENTER)
    text(s, heading, 1.73, y+.15, 2.25, .4, 18, WHITE, True)
    text(s, body, 4.0, y+.14, 8.1, .52, 15, MUTED)

# 5 — logic
s = base(5, 'Kiểm soát nghiệp vụ', 'Không ghi công khi chưa đủ điều kiện',
         'Mỗi quyết định có đường kiểm tra rõ ràng trong database và audit.')
card(s, .7, 2.55, 3.8, 3.4, '01', 'Đúng người', 'Chỉ hồ sơ còn hiệu lực và đã đồng ý; từ chối kết quả không đủ tin cậy.')
card(s, 4.76, 2.55, 3.8, 3.4, '02', 'Đúng trạng thái', 'Chặn quét trùng; kiểm tra ca, giờ vào/ra và đơn nghỉ đã duyệt.', AMBER)
card(s, 8.82, 2.55, 3.8, 3.4, '03', 'Có dấu vết', 'Lưu scan log, audit thay đổi và cảnh báo cần HR xem xét.')

# 6 — insights
s = base(6, 'Khai thác dữ liệu', 'Một lần ghi nhận, nhiều góc nhìn',
         'Dashboard, Attendance, Reports và AI Assistant truy vấn cùng dữ liệu chấm công.')
for i, (heading, body) in enumerate([
    ('ATTENDANCE', 'Xem giờ vào/ra, nguồn dữ liệu và trạng thái theo nhân viên, kỳ.'),
    ('ANOMALIES', '8 quy tắc R1–R8 rà soát trường hợp cần kiểm tra, kèm bằng chứng.'),
    ('REPORTS + AI', 'Tổng hợp PDF/Excel và hỏi đáp theo quyền truy cập của từng vai trò.'),
]):
    y = 2.58 + i * 1.27
    shape(s, .78, y, 11.75, 1.0)
    text(s, heading, 1.06, y+.18, 2.8, .35, 18, MINT, True)
    text(s, body, 4.0, y+.16, 8.1, .62, 16, WHITE)

# 7 — demo
s = base(7, 'Kịch bản trình diễn', 'Demo 3 phút: nhìn thấy dữ liệu đi hết vòng',
         'Chuẩn bị sẵn HR, một nhân viên thử nghiệm đã đồng ý và thiết bị kiosk.')
for x, n, heading, body in [
    (.7, '00:00', 'Đăng ký', 'HR chọn nhân viên và xác nhận đồng ý.'),
    (3.74, '00:45', 'Quét', 'Nhân viên đứng trước webcam kiosk.'),
    (6.78, '01:30', 'Ghi công', 'Xem giờ vào/ra và scan log.'),
    (9.82, '02:15', 'Giải thích', 'Mở cảnh báo hoặc báo cáo từ cùng dữ liệu.'),
]:
    shape(s, x, 2.75, 2.78, 3.05)
    text(s, n, x+.18, 3.0, 2.4, .4, 18, MINT, True)
    text(s, heading, x+.18, 3.63, 2.4, .46, 20, WHITE, True)
    text(s, body, x+.18, 4.32, 2.4, 1.07, 14, MUTED)
text(s, 'Nếu camera/model lỗi: trình bày phương án chấm công thay thế và HR xác minh.', .78, 6.28, 11.6, .4, 15, AMBER)

# 8 — status
s = base(8, 'Trạng thái & bước tiếp', 'Prototype đã có nền tảng; chất lượng cần đo trên máy thật',
         'Thông điệp trung thực giúp phần demo đáng tin hơn lời khẳng định chưa được kiểm chứng.')
shape(s, .72, 2.55, 5.82, 3.38)
text(s, 'ĐÃ KIỂM TRA', 1.0, 2.88, 5.1, .47, 18, MINT, True)
text(s, 'Backend: bộ test qua\nPortal: 84/84 test, build qua\nKiosk: 9/9 test, build qua', 1.0, 3.52, 5.0, 1.7, 19, WHITE)
shape(s, 6.8, 2.55, 5.82, 3.38)
text(s, 'CẦN XÁC NHẬN', 7.08, 2.88, 5.1, .47, 18, AMBER, True)
text(s, 'Webcam và model trên kiosk thật\nĐộ chính xác, ảnh giả và P95\nNgưỡng nhận diện sau thử 20–30 người', 7.08, 3.52, 5.0, 1.75, 18, WHITE)
text(s, 'Bước kế tiếp: cài model → thử nhóm nhỏ → hiệu chỉnh → mở rộng demo.', .8, 6.25, 11.6, .5, 17, MINT, True)

OUT.parent.mkdir(exist_ok=True)
prs.save(OUT)
print(OUT)
