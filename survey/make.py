# Builds phieu-khao-sat.html; print it to PDF with Chrome.
Q = [  # (question, hint, options, columns)
 ("Ông/Bà bao nhiêu tuổi?", "", ["60 – 69", "70 – 79", "80 – 89", "90 trở lên"], 4),
 ("Ông/Bà đang sống với ai?", "", ["Một mình", "Vợ / chồng", "Con cháu", "Nơi chăm sóc"], 2),
 ("Ông/Bà có hay được trò chuyện không?", "", ["Hằng ngày", "Thỉnh thoảng", "Rất ít"], 3),
 ("Ông/Bà có muốn có một robot nhỏ để trò chuyện không?", "", ["Muốn", "Muốn thử trước", "Không muốn"], 3),
 ("Ông/Bà muốn robot giúp việc gì?", "chọn nhiều ô được",
  ["Trò chuyện, hỏi thăm", "Kể chuyện, đọc thơ", "Mở nhạc", "Đọc tin tức",
   "Nhắc uống thuốc", "Trả lời câu hỏi", "Gọi cho con cháu", "Đố vui"], 2),
 ("Ông/Bà thích nói chuyện về gì?", "chọn nhiều ô được",
  ["Gia đình, con cháu", "Sức khỏe", "Chuyện ngày xưa", "Tin tức", "Thơ ca, âm nhạc", "Trồng cây, làm vườn"], 2),
 ("Khi nào robot nên nói chuyện?", "", ["Khi tôi gọi", "Robot tự hỏi thăm", "Cả hai"], 3),
 ("Ông/Bà thích robot nói thế nào?", "chọn nhiều ô được", ["Chậm, rõ", "Ngắn gọn", "Giọng nam", "Giọng nữ", "Giọng quê mình"], 3),
 ("Ông/Bà lo điều gì?", "chọn nhiều ô được",
  ["Khó dùng", "Robot nghe không rõ", "Robot trả lời sai", "Bị ghi âm, ghi hình", "Không lo gì"], 2),
]
def question(n, q, hint, opts, cols):
    h = f' <span class="hint">({hint})</span>' if hint else ""
    boxes = "".join(f'<div class="o"><i></i>{o}</div>' for o in opts)
    return f'<section><h2>{n}. {q}{h}</h2><div class="g c{cols}">{boxes}</div></section>'
body = "".join(question(i, *q) for i, q in enumerate(Q, 1))
line = '<div class="line"></div>'
html = f'''<!doctype html><html lang="vi"><meta charset="utf-8"><title>Phiếu khảo sát</title><style>
@page {{ size:A4; margin:14mm 16mm; }}
body {{ font:16pt/1.35 Arial, sans-serif; color:#000; margin:0; }}
h1 {{ font-size:22pt; text-align:center; margin:0 0 3mm; line-height:1.25; }}
.intro {{ margin:0 0 4mm; }}
section {{ break-inside:avoid; border-top:1.5pt solid #000; padding:3.5mm 0 4mm; }}
h2 {{ font-size:17pt; margin:0 0 3mm; }}
.hint {{ font-weight:normal; font-style:italic; font-size:14pt; }}
.g {{ display:grid; gap:4mm 3mm; }} .c2 {{ grid-template-columns:1fr 1fr; }}
.c3 {{ grid-template-columns:repeat(3,1fr); }} .c4 {{ grid-template-columns:repeat(4,1fr); }}
.o {{ display:flex; align-items:center; gap:2.5mm; }}
.o i {{ width:6.5mm; height:6.5mm; border:1.5pt solid #000; border-radius:1mm; flex:none; }}
.line {{ border-bottom:1pt dotted #000; height:9mm; }}
.thanks {{ text-align:center; font-weight:bold; margin:3mm 0; }}
.staff {{ break-inside:avoid; border:1pt solid #777; padding:2mm 3mm; font-size:11pt; line-height:1.8; }}
</style>
<h1>PHIẾU HỎI Ý KIẾN<br>ROBOT BẠN TRÒ CHUYỆN</h1>
<p class="intro">Kính thưa Ông/Bà! Cháu đang làm một robot nhỏ biết trò chuyện với người cao tuổi. Cháu xin hỏi ý kiến Ông/Bà.
Ông/Bà không cần ghi tên, và có thể dừng bất cứ lúc nào.<br><b>Cách trả lời:</b> đánh dấu ✓ vào ô vuông.</p>
{body}
<section><h2>10. Ông/Bà mong robot làm điều gì nhất?</h2>{line*3}</section>
<p class="thanks">CHÁU CẢM ƠN ÔNG/BÀ!</p>
<div class="staff"><b>Dành cho người phỏng vấn</b><br>Mã phiếu: ............ &nbsp; Ngày: ..../..../........ &nbsp; Địa điểm: ......................................<br>
Hình thức: ☐ Tự điền &nbsp; ☐ Được đọc và ghi giúp<br>Ghi chú: .......................................................................................................................</div></html>'''
open("phieu-khao-sat.html", "w", encoding="utf-8").write(html)
