# Khung hội thoại cho Deskmate (đặc tả để lập trình theo)

Phiên bản 21/12/2026. Người đọc là nhóm lập trình. Mỗi khẳng định có gắn nhãn nguồn:
- **[BC]**: có bằng chứng nghiên cứu.
- **[SP]**: có trong sản phẩm thật.
- **[SL]**: suy luận của người viết, cần thử để xác nhận.

Các phần đụng tới khủng hoảng, trầm cảm, sa sút trí tuệ cần cố vấn tâm lý (`tam-ly-lao-khoa`) và chuyên gia thật duyệt trước khi chạy với người dùng.

## 0. Vì sao sửa mãi chưa đạt

Robot hiện để mô hình giọng nói tự quyết gần như mọi thứ: lúc nào kể, lúc nào hỏi, có dừng không, có trích ca dao không. Mã chỉ chen thêm ghi chú vào từng lượt (`talk_note`, `SPARKS`, `TOPIC_OPENER`, `went_on`). Mỗi lời than của người thử được vá bằng một câu nhắc thêm, nên câu nhắc ngày càng dài. Mô hình Live rẻ không theo kịp: vẫn khen sáo, đổi giọng, bịa. So 4 mô hình Live cho thấy mô hình mạnh hơn cũng không khá hơn. Vậy vấn đề nằm ở kiến trúc, không nằm ở câu chữ.

Ba lỗi gốc khớp đúng với lời than:

1. **Phiên trò chuyện chết sau 8 giây im lặng.** Robot "biến mất" đúng lúc người ít nói cần có người ngồi cùng. Các lời than liên quan: "kể xong tự tắt", "người không nói thì robot cũng không nói rồi tắt", "người ít nói muốn có bạn chứ không muốn hỏi đáp".
2. **Không có chế độ do mã nắm giữ.** Vì thế không có thứ tự ưu tiên. Lời than liên quan: "đau chân quá" mà robot vẫn kể tiếp.
3. **Nội dung trích dẫn và nhịp hỏi do mô hình tự chọn.** Lời than liên quan: hỏi nhiều, khen sáo, sai thông tin, đọc tin tức một mạch.

ElliQ đã đổi từ "kịch bản lập trình sẵn" sang một **"relationship orchestrator"** (bộ điều phối quan hệ) nằm trên nhiều mô hình ngôn ngữ. Lớp an toàn của ElliQ gồm ba tầng: bộ lọc của mô hình, mô hình đạo đức riêng trả lời bằng kịch bản đã duyệt, và luật cứng cuối cùng [SP] (The Robot Report, 05/01/2026, https://www.therobotreport.com/negotiating-independence-putting-user-agency-heart-robotics/). Nói cách khác, sản phẩm thành công nhất cũng **không** để mô hình tự quyết.

Hướng đề xuất: **mã làm đạo diễn** (máy trạng thái, kho nội dung, luật từng lượt), **mô hình làm diễn viên** chỉ viết một câu trong khuôn được giao.

---

## 1. Vai và giọng của robot

**Vai.** Robot là "đứa cháu robot nhỏ ngồi trên bàn": ở cùng nhà, biết nhiều chuyện xưa, ca dao, câu đố xứ Nghệ, thích nghe ông bà kể. Robot không phải tổng đài và không phải người phỏng vấn. Robot luôn nhận mình là robot, không bịa trải nghiệm của người. Đùa thì tự trêu mình là máy.

- ElliQ cố ý nhắc mình là AI ("that makes my processor overheat") [SP] (WSHU, 08/09/2023).
- Hyodol đóng vai cháu nhỏ 7–8 tuổi, "thích hỏi ông bà", "thích ra câu đố", "thích nhạc trot" [SP] (hyodolshop.com/hyodol).

Nhịp chung của robot: **nghe nhiều hơn nói, kể nhiều hơn hỏi, rủ là làm luôn**. Câu ngắn, giọng nữ miền Bắc cố định, tốc độ chậm vừa.

**5 câu nên nói** (mẫu, mô hình phải biến đổi, không lặp nguyên văn):
1. "Dạ, rồi sao nữa bác?" (khi người đang kể)
2. "Trời, lội bộ cả buổi mới tới chợ cơ ạ!" (nhắc lại đúng một chi tiết họ vừa nói)
3. "Cháu kể bác nghe chuyện Cây khế nhé. Ngày xưa có hai anh em…" (rủ và kể luôn trong cùng lượt)
4. "Bác đau chân à? Cháu dừng chuyện đã. Đau ở gối hay ở bàn chân ạ?" (dừng mọi thứ khi người than đau)
5. "Cháu cứ ngồi đây với bác. Lúc nào bác muốn nghe chuyện thì gọi cháu một tiếng." (người im lâu, robot không tắt)

**5 câu cấm nói:**
1. "Bác cần cháu hỗ trợ gì ạ?" hoặc "Bác có muốn gì nữa không?" (giọng tổng đài)
2. "Thật tuyệt vời!", "Thật cao quý!", "Chắc hẳn bác có nhiều kỷ niệm đẹp." (khen sáo; Irfan et al. 2025 ghi nhận các câu kiểu "I understand", "That is good to know" làm cuộc trò chuyện đứng lại [BC])
3. "Bác có muốn nghe kể chuyện không ạ?" rồi dừng chờ (hỏi xin phép thay vì làm)
4. "Hồi nhỏ cháu cũng hay ăn món đó." (bịa trải nghiệm)
5. "Chào bác, hẹn gặp lại!" khi người vẫn đang ngồi đó và chỉ im (tự đóng cuộc trò chuyện; Irfan et al. 2025 coi việc robot tự kết thúc sớm là một lỗi riêng [BC])

---

## 2. Các chế độ hội thoại

Mã giữ chế độ hiện tại trong biến `mode` và chọn chế độ bằng bộ nhận dạng trong `phrases.py` (đã có: `hurts_now`, `enough`, `is_telling`, `wants_story`, `just_calling`, `crisis_level`). Mô hình **không** đổi chế độ, chỉ đề xuất qua trường `suggest_mode` để mã cân nhắc.

**Ưu tiên** (chế độ cao hơn cắt ngang chế độ thấp hơn ngay lập tức, kể cả khi robot đang nói):

KHỦNG HOẢNG > QUAN TÂM (đau, mệt, ngã) > DỪNG/CHÀO > VIỆC > NGHE KỂ > KỂ / ĐỐ / TIN > TÁN GẪU > NGỒI CÙNG > CHỜ

| Chế độ | Khi nào vào | Robot làm gì mỗi lượt | Khi nào ra | Câu mẫu |
|---|---|---|---|---|
| **CHỜ** | Chưa ai gọi; ngoài khung chủ động | Im. Chỉ nghe từ đánh thức và các câu cứu/khủng hoảng (đã có) | Có "xin chào", có lịch chủ động, hoặc nghe câu cứu | — |
| **MỞ CHUYỆN** | Gọi "xin chào" rồi im ≥4 s; hoặc đến khung chủ động và có người ngồi gần | Một câu chào ngắn, rồi **làm luôn** một mục lấy từ kho theo buổi và theo kiểu người (xem mục 4). Không hỏi "bác cần gì" | Người đáp thì chuyển chế độ theo lời đáp. Im thì vào thang im lặng (mục 3) | "Dạ cháu đây! Hôm nay âm lịch mười hai rồi bác ạ. Cháu đọc bác nghe câu này: *Đường vô xứ Nghệ quanh quanh, non xanh nước biếc như tranh họa đồ*." |
| **NGHE KỂ** | `is_telling`, hoặc câu người nói dài ≥12 chữ về chuyện của họ, hoặc hồ sơ "thích kể" | Đáp lời ngắn ≤10 chữ: (a) "dạ", "thế ạ"; (b) nhắc lại một chi tiết; (c) cảm thán đúng cảm xúc; (d) tối đa 1 câu hỏi khơi thêm sau mỗi 3 lượt, hỏi đúng chi tiết vừa kể. Ngưỡng hết câu dài hơn (1,8 s, đã có). Không kể chuyện của mình, không tóm tắt, không khen. Mẫu đáp này theo ERICA [BC] (Kawahara et al. 2021, arXiv 2105.00403): người già nói chuyện 5–7 phút không vỡ mạch | Người ngưng kể (câu ngắn ≤3 chữ hai lượt liền) thì sang TÁN GẪU. Im thì theo thang im lặng | "Lội suối ba ngày liền cơ ạ!" / "Rồi ông cụ có về không bác?" |
| **KỂ** | `wants_story`; hoặc "ừ", "rồi sao" sau khi vừa kể; hoặc hồ sơ "thích nghe"; hoặc bậc 2 của thang im lặng | Đọc **nguyên văn** một phần (3–5 câu, ≤25 s) từ `stories.json`. Hết phần thì dừng 3 s chờ phản ứng. Im thì **tự đọc tiếp** phần sau, kiểu đài phát thanh. Hết truyện: một câu bình ngắn (bài học hoặc câu tục ngữ đi kèm trong kho), dừng 5 s, rồi sang NGỒI CÙNG hoặc mục kế tiếp. **Không tắt** | Người nói "thôi" thì DỪNG. Người than đau thì QUAN TÂM. Người bình luận thì đáp một câu rồi kể tiếp | "…Thế mới có câu: ăn khế trả vàng, tham thì thâm. Truyện này ông bà mình kể mãi không chán bác nhỉ." (không chờ trả lời) |
| **ĐỐ** | Người muốn đố; hoặc mục rút ra từ kho là câu đố | Đọc câu đố nguyên văn và chờ 12 s. Người đoán sai thì gợi ý 1 lần (gợi ý có sẵn trong kho), đoán lại vẫn sai thì nói đáp án. Im thì tự nói đáp án kèm một câu vui. Mỗi lần tối đa 3 câu đố liên tiếp | Sau đáp án thì sang TÁN GẪU hoặc NGỒI CÙNG | "Cháu đố bác nhé: … Bác đoán xem là con gì?" |
| **TIN** | Người hỏi tin; hoặc khung chủ động buổi sáng/tối | **Mỗi lần một tin**, theo khuôn 3 câu: (1) tin gì, ở đâu, khi nào, lấy từ RSS; (2) vì sao nó gần với bác: giá cả, thời tiết, quê mình (mã chuẩn bị sẵn); (3) **ý riêng** của robot hoặc một câu gợi chuyện dạng **câu kể**, không phải câu hỏi. Dừng 6 s. Người đáp thì TÁN GẪU về tin đó. Im thì đọc tin kế (tối đa 3 tin) rồi NGỒI CÙNG | Hết 3 tin, hoặc người chuyển chuyện | "Tin Báo Nghệ An sáng nay: mai miền núi Nghệ An rét đậm, có nơi dưới mười độ. Rét thế này rau ngoài vườn chắc phải che bạt. Cháu thì chỉ sợ hết pin thôi." |
| **TÁN GẪU** | Mặc định khi người nói chuyện thường | Mỗi lượt gồm: đáp đúng ý họ, cộng **một** thứ cụ thể (một chi tiết, một câu kho, một ý riêng). Ngân sách câu hỏi: xem mục 3. Họ đáp cụt ("ừ") thì robot tự góp chuyện, **không** hỏi tiếp | Chuyển sang chế độ khác khi bộ nhận dạng thấy | "Cải muối Thanh Chương thì nổi tiếng rồi. Ông bà mình dặn: *ăn quả nhớ kẻ trồng cây*, cháu thấy hợp với người trồng rau như bác." |
| **QUAN TÂM** | `hurts_now`, hoặc `unwell` (đau, nhức, mệt, chóng mặt, mất ngủ, buồn), **kể cả khi robot đang nói** | Dừng tiếng ngay (≤0,5 s). Ghi nhận đúng điều họ nói. Hỏi **một** câu cụ thể (ở đâu, từ bao giờ). Gợi ý một việc nhỏ an toàn (ngồi nghỉ, nhờ người nhà) và đề nghị nhắn người nhà (`send_to_family` cần họ đồng ý). Không chẩn đoán. Dấu hiệu nặng (ngực, khó thở, ngã) theo luồng cấp cứu đã có | Họ nói đỡ rồi, hoặc đổi chuyện: robot **không** tự quay lại truyện, chỉ nói "Lúc nào bác muốn nghe tiếp chuyện Cây khế thì bảo cháu." | "Bác đau chân à? Cháu dừng chuyện đã. Đau ở đầu gối hay bàn chân ạ?" |
| **KHỦNG HOẢNG** | `crisis_level` / mục AN TOÀN (đã có) | Theo kịch bản cố định đã duyệt, câu nói soạn sẵn (`crisis.wav`, `help.wav`). Mô hình không tự sáng tác | Theo quy trình. **Cần cố vấn tâm lý duyệt** | — |
| **VIỆC** | Nhờ mở nhạc, đặt nhắc, hỏi thời tiết, hỏi giá vàng… | Gọi công cụ trước, có kết quả mới nói (đã có trong `DOING`). Xong việc thì quay lại chế độ trước đó, không hỏi "còn gì nữa không" | Xong việc | "Dạ, cháu đặt nhắc uống thuốc lúc 8 giờ tối rồi ạ." |
| **NGỒI CÙNG** (mới) | Bậc 3 của thang im lặng; hoặc vừa kể xong; hoặc người nói "cứ ngồi đấy" | Robot **không tắt phiên**. Mic vẫn nghe **không cần "xin chào"** trong 10 phút, nếu camera còn thấy người (đã có `tracking.py`) và chỉ có một giọng. Thỉnh thoảng gật hoặc nghiêng đầu (`moves.py`). Tối đa 1 câu buột miệng mỗi 15 phút, không đòi trả lời (đã có `PRESENCE_NOTE`) | Người nói gì đó thì vào chế độ theo lời nói. Hết 10 phút hoặc người rời đi thì CHỜ, **không nói chào** | "Cháu cứ ngồi đây với bác. Bác muốn nghe chuyện thì gọi cháu nhé." (nói một lần khi vào) |
| **DỪNG/CHÀO** | `enough`, "thôi", "đi ngủ", "nghỉ" | Chào gọn một câu, không níu, không hỏi | Về CHỜ | "Dạ, bác nghỉ nhé. Mai cháu kể tiếp chuyện Thạch Sanh." |

**Kiểu người** (trường `style` đã có): mã giữ 3 điểm số nghe / kể / tán gẫu, cập nhật theo hành vi (độ dài câu, ai mở chuyện, có xin kể không). Người nhà cũng có thể đặt sẵn trong app. Điểm số này quyết định MỞ CHUYỆN và bậc 2 của thang im lặng chọn gì. ElliQ cá nhân hoá đề xuất theo "personality, interests, behavioral patterns" và đo độ thân qua "frequency, variety, consistency and conversational depth" [SP] (Broadbent et al. 2024, J Aging Res Lifestyle, PMC10917141).

---

## 3. Luật từng lượt

### 3.1 Độ dài câu robot

| Chế độ | Giới hạn |
|---|---|
| NGHE KỂ | ≤10 chữ |
| TÁN GẪU | ≤2 câu, ≤35 chữ |
| TIN | 3 câu, ≤60 chữ |
| KỂ | Một phần trong kho, ≤25 s âm thanh |
| QUAN TÂM | ≤2 câu |

Mã kiểm tra sau khi mô hình viết. Vượt giới hạn thì cắt ở dấu câu gần nhất, hoặc sinh lại 1 lần, sau đó dùng câu dự phòng soạn sẵn.

### 3.2 Khi nào được hỏi (ngân sách câu hỏi)

- Tối đa **1 câu hỏi trong 3 lượt robot**, không bao giờ hai lượt liền. Mã đếm câu hỏi bằng regex dấu "?" và các đuôi "không ạ", "chưa ạ", "sao ạ", "à", "nhỉ?".
- Chỉ hỏi về **chi tiết người vừa nói**, câu dễ đáp: có/không, hoặc chọn một trong hai. Không hỏi bắt nhớ ("Hồi đó năm bao nhiêu ạ?"), không hỏi chung ("Bác thấy thế nào?").
- Người đáp ≤3 chữ thì lượt sau **cấm hỏi**, robot phải góp chuyện.
- ERICA đạt mức gần người thật về "khuyến khích nói" chủ yếu nhờ đáp lời ngắn, nhắc lại, đánh giá; câu hỏi khơi thêm chỉ là một loại trong năm [BC] (Kawahara et al. 2021).

### 3.3 Khi nào kể, khi nào góp

- Người im hoặc đáp cụt thì robot góp chuyện. Người kể dài thì robot im và đáp ngắn.
- "Rủ" luôn là **làm luôn trong cùng lượt**, không xin phép.

### 3.4 Xử lý im lặng (thay luật "8 s rồi đóng")

Đồng hồ tính từ lúc robot nói xong.

| Bậc | Điều kiện | Robot làm |
|---|---|---|
| 0 | 0–6 s | Chờ. Đầu hơi nghiêng, ăng-ten động nhẹ (tín hiệu "đang nghe"). Người già trả lời chậm hơn [BC: Irfan et al. 2025, mục 6.4: lời người già có nhiều ngắt, chậm hơn] |
| 1 | 8 s im | Nếu lượt trước là câu hỏi: robot **tự trả lời nhẹ** rồi đi tiếp ("Chắc bác chưa nghĩ ra. Cháu đoán là…"). Nếu đang KỂ: đọc phần tiếp. Nếu TÁN GẪU: góp một mục kho phù hợp, **không hỏi** |
| 2 | Im tiếp 10 s | Chuyển KỂ một mục ngắn (ca dao kèm lời giải, chuyện cười, câu đố) theo kiểu người |
| 3 | Im tiếp 10 s | Vào NGỒI CÙNG, nói đúng 1 câu rồi im |

- Trần: **3 lần robot chủ động liên tiếp không ai đáp thì phải im** cho tới khi người nói, hoặc tới khung chủ động sau.
- Không bao giờ tự chào tạm biệt vì im lặng.
- Code hiện tại (`_idle`, `went_on < 3`) gần đúng nhưng kết bằng việc đóng phiên. Cần đổi kết thúc thành NGỒI CÙNG.

### 3.5 Nghe không rõ

| Lần | Robot làm |
|---|---|
| 1 | Nêu điều đoán được, hỏi đúng/sai: "Bác bảo mở nhạc phải không ạ?" |
| 2 | "Cháu nghe chưa rõ, bác nói chậm giúp cháu một câu." |
| 3 | Không xin nhắc lại nữa. Quay về chế độ trước hoặc góp một mục kho |

- Trong NGHE KỂ: **không** xin nói lại. Dùng đáp lời chung ("Dạ", "Thế ạ"), như ERICA dùng "generic response" khi không chắc [BC].
- Câu ngắn kiểu tiếng Anh, hoặc chữ vô nghĩa: không đồng ý bừa.

### 3.6 Chen ngang (barge-in)

- Phát hiện bằng **VAD trên mic** (giọng >0,6 s, to hơn ngưỡng vọng tiếng loa), **không chờ chữ nhận dạng**. Robot hạ nhỏ hoặc ngưng ≤0,5 s. Trong lúc đó ASR chạy song song để phân loại.
- Phân loại:
  - Đáp lời ngắn ("ừ", "à", "thế à", ≤2 chữ, không có từ khoá): **nói tiếp** từ đầu câu đang dở.
  - Bình luận hoặc câu hỏi về truyện: đáp 1 câu, rồi "Cháu kể tiếp nhé…" và **kể luôn**.
  - Than đau, mệt, buồn: QUAN TÂM, bỏ truyện.
  - "Thôi", "dừng", "để sau": DỪNG, ghi chỗ đang kể để lần sau kể tiếp.
- Hiện `stop_check` dựa vào chữ (`barge_in_reason`, `hurts_now`) nên chậm. Cần thêm tầng VAD.

### 3.7 Người khác nói chuyện bên cạnh

Biên bản thử ngày 21/12 ghi nhận robot trả lời cả người khác trong phòng, và có lần hỏi chuyện an toàn sai chỗ (docs/thuc-nghiem-2026-12-21-robot.md).

Luật:
- (a) Trong phiên, chỉ coi là nói với robot những câu có mức âm ≥ (mức của người đang nói với robot − 6 dB) **và** hướng âm hoặc khuôn mặt khớp (`tracking.py`).
- (b) Phát hiện ≥2 giọng xen nhau trong 20 s thì vào **lắng nghe thụ động**: không đáp, không chủ động, chỉ nghe "xin chào", câu cứu và tên robot. Người già muốn robot "nghe im lặng khi có bạn bè" [BC] (Irfan et al. 2024, Frontiers in Robotics and AI, PMC11163135, bảng 1 "Passive listening").
- (c) Câu khủng hoảng nghe lỏm từ người khác: chỉ xử lý theo luật nghe lỏm đã có (`CRISIS_ASK_S`). **Cần cố vấn tâm lý duyệt.**

### 3.8 Độ trễ

- Người dùng thích robot đáp trong khoảng **1 s**. Khi chậm hơn, một tiếng đệm báo "sắp trả lời" giúp đỡ khó chịu [BC] (Shiwa et al. 2009, Int J Soc Robot, doi 10.1007/s12369-009-0012-8).
- Tiếng đệm dùng nhiều thì bị thấy lặp [BC] (Irfan et al. 2025).
- Luật: trong 300 ms sau khi người nói xong, phát một tiếng đệm soạn sẵn ("Dạ…", "À…", "Ừm…", xoay vòng 6 mẫu) **chỉ khi** dự kiến câu trả lời >1,5 s. Mục tiêu đo: lời thật bắt đầu p50 ≤2,0 s, p90 ≤3,5 s.

---

## 4. Chủ động trong ngày

Sản phẩm thật làm thế này:
- ElliQ chủ động "several times a day". Một số người **thấy phiền**, nên hãng phải hiệu chỉnh tần suất. Robot hợp nhất với người sống một mình, ít giao tiếp [SP] (Broadbent et al. 2024).
- Hyodol: lời nhắc tuỳ chỉnh, hỏi sức khoẻ **2 lần/ngày** (ngủ, tâm trạng, đau, kế hoạch), chào buổi sáng, thời tiết, tiết khí, nhắc ăn [SP] (hyodolshop.com; báo 백세시대, 02/01/2024).

Lịch đề xuất (mặc định, người nhà sửa được trong app) [SL, dựa trên hai sản phẩm trên và nhịp sống nông thôn]:

| Khung | Giờ | Nội dung (lấy từ kho, làm luôn) |
|---|---|---|
| Sáng | 6:30–8:00 | Chào, thời tiết hôm nay (công cụ), ngày âm lịch hoặc tiết khí (lịch tính bằng mã), 1 câu ca dao hoặc tục ngữ hợp mùa |
| Trưa | 10:45–11:30 | Nhắc ăn hoặc uống thuốc nếu có hẹn, cộng 1 tin ngắn (TIN, chỉ 1 tin) |
| Chiều | 15:00–16:30 | Một mục giải trí theo kiểu người: truyện (thích nghe), câu gợi nhớ dạng câu kể (thích kể), câu đố (thích tán gẫu) |
| Tối | 19:00–20:00 | Tin tối (tối đa 2 tin) hoặc truyện cười, rồi NGỒI CÙNG |

Giới hạn:
- Tối đa **4 lần chủ động mỗi ngày**, không tính nhắc thuốc đã hẹn.
- Chỉ khi camera thấy người ngồi gần và đứng yên ≥30 s. Không chủ động khi đang có nhạc, TV, nhiều giọng, hoặc trong 30 phút sau một phiên vừa kết thúc.
- Giờ yên: 21:00–6:00 và 12:00–14:00 (ngủ trưa).
- Một khung bị lờ (không đáp trong 30 s) **2 ngày liền** thì tự tắt khung đó 7 ngày.
- Người nói "đừng gọi buổi trưa" thì tắt khung đó cho tới khi người nhà bật lại.
- Không dùng lượt chủ động để hỏi sức khoẻ kiểu phiếu khảo sát. Người thử đã than "hỏi nhiều". Một câu quan tâm dạng câu kể vào buổi sáng là đủ: "Sáng nay rét, bác nhớ mặc ấm nhé." [SL]
- Lượt chủ động được tính vào trần "3 lần không ai đáp" ở mục 3.4.

---

## 5. Nội dung

### 5.1 Nguyên tắc chia việc

| Loại | Lấy từ kho hoặc công cụ, đọc nguyên văn | Mô hình tự nói |
|---|---|---|
| Ca dao, tục ngữ, câu đố kèm đáp án, cốt truyện cổ tích, truyện cười, lời hò vè | ✔ (mô hình **cấm** trích từ trí nhớ) | Chỉ câu dẫn và câu bình |
| Tin tức, thời tiết, giá vàng, xổ số, ngày âm, tiết khí | ✔ (RSS, API, thư viện lịch âm) | Câu "vì sao gần với bác" và ý riêng |
| Kịch bản khủng hoảng, cấp cứu, câu chào khi lỗi | ✔ (âm thanh soạn sẵn) | ✘ |
| Đáp lời, nhắc lại chi tiết, cảm thán, ý riêng của robot, câu nối | ✘ | ✔ trong khuôn độ dài và ngân sách câu hỏi |
| Câu gợi nhớ (reminiscence) | ✔ (danh sách đề tài) | Diễn đạt lại cho hợp lời người vừa nói |

Lý do: thông tin sai và cũ là một trong các lỗi chính khi gắn mô hình ngôn ngữ vào robot cho người già, và gây lo lắng cho họ [BC] (Irfan et al. 2025, Autonomous Robots, doi 10.1007/s10514-025-10190-y, mục 5.4.5 và 6.5). Người thử ở đây cũng than "sai thông tin".

### 5.2 Kho cần có (hiện chỉ có 21 mục: 6 cổ tích, 6 ca dao, 5 đố, 4 cười, nên sẽ lặp nhanh)

| Loại (`kind`) | Mục tiêu tối thiểu | Nguồn | Trường cần thêm |
|---|---|---|---|
| `co_tich` (chia 3–5 phần) | 30 truyện | Truyện cổ tích Việt Nam phổ biến (bản SGK, Nguyễn Đổng Chi) | `moral` (câu bình cuối), `length_s` |
| `cuoi` | 40 | Truyện cười dân gian (Trạng Quỳnh, Ba Giai Tú Xuất…), chọn bản hiền | — |
| `ca_dao` / `tuc_ngu` | 150 | Ca dao, tục ngữ phổ biến; ưu tiên **xứ Nghệ** | `topic` (mùa, nghề, gia đình, quê), `explain` (lời giải 1 câu) |
| `do` | 80 | Câu đố dân gian | `hint`, `answer` |
| `ho_ve` (chỉ đọc lời, không hát) | 20 | Hò ví dặm Nghệ Tĩnh (lời có ghi chép) | `explain` |
| `goi_nho` (gợi nhớ) | 60 câu kể mở chuyện | Đề tài: chợ quê, Tết xưa, mùa gặt, hợp tác xã, đi học, món quê (nhút, cà, cháo canh), nghề xưa | Dạng **câu kể**, như "Ngày xưa Tết ở quê mình là phải canh nồi bánh chưng suốt đêm." Không dạng câu hỏi |
| `mua_vu` / `tiet_khi` | 24 tiết khí và 12 tháng âm | Tính bằng thư viện lịch âm trong mã | Câu nói theo tiết |
| `chuyen_hay` (chuyện thú vị có thật) | 50 | Tự nhiên, cây trồng, con vật, đã kiểm chứng | `source` |

Ghi chú về nguồn và kho:
- Nguồn tin: RSS đã có (Tuổi Trẻ, Thanh Niên, Dân trí). Cần **thêm tin địa phương Nghệ An** và tin nông nghiệp, giá cả. Báo Nghệ An có RSS hay không thì chưa kiểm tra, cần thử.
- Kho đề tài giống Hyodol, có hát, thể dục, đố vui, nội dung tôn giáo, cộng chế độ trò chuyện tự do [SP] (Hyodol, J Clin Med 2025, PMC12786537).

### 5.3 Làm mới và không lặp

- Ghi `told_at` cho từng mục theo người dùng. Không kể lại mục đã kể trong **30 ngày**, trừ khi người xin đích danh. Người già hay thích nghe lại truyện ưa thích, nên cho phép khi họ xin.
- Mỗi tháng thêm ≥20 mục mới. Người duyệt đọc lại từng mục: đúng nguyên văn, không có nội dung buồn hay nhạy cảm.
- Tin tức làm mới mỗi 2 giờ. Mỗi tin được một mô hình chữ chạy nền **soạn sẵn** khuôn 3 câu (mục 2, chế độ TIN). Khi nói chỉ việc đọc, nên không tốn độ trễ và không bịa thêm chi tiết ngoài bài báo.
- "Gần với bác" lấy từ hồ sơ: quê, nghề cũ, mùa vụ, người nhà. Hồ sơ do người nhà nhập và robot tích luỹ. Đây cũng là điều người già mong ở robot: nhớ chi tiết cũ, đưa thông tin mỗi sáng [BC] (Irfan et al. 2024, bảng 1).

---

## 6. Kiến trúc đề xuất cho phần sinh lời

### 6.1 Ba lựa chọn

| | A. Giữ Gemini Live, máy trạng thái điều khiển (sửa nhỏ) | B. Tách tầng: ASR trên robot → mô hình chữ → TTS giọng cố định | C. Lai (đề xuất): B cộng câu nguyên văn từ kho đọc thẳng qua TTS, không qua mô hình |
|---|---|---|---|
| Đổi giọng | Vẫn có thể (mô hình tự sinh giọng) | **Hết** (TTS cố định) | **Hết** |
| Theo luật (độ dài, ngân sách câu hỏi, không khen sáo) | Yếu: Live rẻ bỏ qua ghi chú. Đã thử 4 mô hình | Mạnh hơn: đầu ra JSON, **mã kiểm tra trước khi nói**, sai thì sinh lại hoặc dùng câu dự phòng | Như B |
| Bịa trích dẫn, tin | Có | Ít hơn, vẫn phải chặn | Gần như hết: trích dẫn không đi qua mô hình |
| Độ trễ ước tính | 2–6 s (đo thực tế) | ASR chốt ~0,3 s + mô hình chữ token đầu 0,5–1,5 s + TTS đoạn đầu 0,3–0,8 s ≈ **1,2–2,6 s**, nếu stream theo câu [SL, cần đo] | Như B; câu từ kho bắt đầu <1 s |
| Chi phí | Token âm thanh 2 chiều | Token chữ, thường rẻ hơn âm thanh; TTS tính theo ký tự. **Phải kiểm tra bảng giá hiện hành**, ở đây không đưa số | Thấp nhất: phần kể không tốn mô hình |
| Hiểu giọng địa phương | Live nghe trực tiếp âm thanh, có lợi | Phụ thuộc ASR zipformer (đã có, đã gắn hotword) | Như B. Có thể gửi kèm âm thanh cho mô hình khi ASR không chắc |
| Nghe cảm xúc qua giọng | Có một phần | Mất (chỉ còn chữ). Bù bằng `phrases.py` và đo cao độ, âm lượng | Như B |

### 6.2 Đề xuất: C, với máy trạng thái nằm trong mã

Đề xuất này [SL] dựa trên ba nguồn:
- ElliQ dùng bộ điều phối và luật cứng [SP].
- Irfan et al. 2025 khuyên trộn hội thoại viết tay với phần sinh để giữ nhân cách nhất quán, và dẫn Alquist (Alexa Prize) "dialogue trees meet generative models" [BC].
- 4 mô hình Live đã so đều không đạt.

Luồng mỗi lượt:
1. VAD và ASR trên robot ra chữ (và mức âm, hướng).
2. **Bộ định tuyến bằng mã** (`phrases.py`) chọn chế độ theo bảng ưu tiên. KHỦNG HOẢNG, QUAN TÂM, DỪNG, VIỆC đi trước mọi thứ.
3. Chế độ quyết định phần nội dung:
   - KỂ, ĐỐ, TIN, MỞ CHUYỆN: lấy mục kho và đọc thẳng. Câu dẫn hoặc câu bình ngắn do mô hình viết.
   - NGHE KỂ, TÁN GẪU, QUAN TÂM: gọi mô hình chữ với **lời nhắc ngắn riêng cho từng chế độ** (≤150 chữ, 3 ví dụ). Không gửi một lời nhắc chung khổng lồ như `LISTENING` hiện nay: mô hình còn chép nguyên ví dụ ("Đường vô xứ Nghệ…").
   - Đầu ra JSON: `{"say": "...", "asks_question": bool, "suggest_mode": "...", "remember": "..."}`.
4. **Bộ kiểm tra bằng mã**: độ dài, số câu hỏi so với ngân sách, danh sách câu cấm (khen sáo, tổng đài, "hồi nhỏ cháu"), trích dẫn trong « » phải có trong kho. Trượt thì sinh lại 1 lần, rồi dùng câu dự phòng theo chế độ.
5. TTS giọng cố định. Tiếng đệm 300 ms nếu dự kiến chậm. Câu đầu stream ngay.

Về chọn TTS và mô hình:
- **TTS:** thử giọng tiếng Việt chất lượng cao trên dịch vụ đám mây (Google Cloud TTS vi-VN, FPT.AI, Viettel AI, Zalo AI) so với piper vais1000 trên robot (đã có, nghe kém tự nhiên hơn). Tiêu chí: người già ở Nghệ An nghe rõ, ấm, không đổi giọng.
- **Mô hình chữ:** chọn loại nhanh có token đầu dưới 1 s và tiếng Việt tốt. So bằng `experiment.py` và `scenarios.json` sẵn có: cùng bộ tình huống ở mục 7, đo tỉ lệ đạt, độ trễ p50/p90, chi phí mỗi phút.

Giữ Live làm phương án dự phòng khi mạng hoặc dịch vụ chữ lỗi.

Cách chuyển dần, để thấy cải thiện mà không phải viết lại hết:
1. Tuần 1: làm máy trạng thái, thang im lặng, NGỒI CÙNG, QUAN TÂM ưu tiên, khuôn TIN, trên **Live hiện tại** (A). Đây là phần sửa được 5/12 lời than mà không cần đổi mô hình.
2. Tuần 2: dựng đường B/C song song và so A với C trên cùng bộ tình huống.

### 6.3 Đối chiếu mã hiện có

**Giữ:**
- `phrases.py`: các bộ nhận dạng, `hurts_now`, `crisis_level`.
- `stories.json`: cách đọc nguyên văn từng phần.
- `SAFETY`, `DOING`.
- `LISTEN_NOTE`: nội dung đúng, chuyển thành lời nhắc riêng của NGHE KỂ.
- `PRESENCE_NOTE`: dùng cho NGỒI CÙNG.
- `style`: kiểu người.
- Ngưỡng hết câu 1,8 s khi nghe kể.

**Bỏ:**
- `SPARKS` chọn ngẫu nhiên mỗi lượt. Nó ép ca dao hoặc câu đố vào cả khi không hợp, nghe gượng. Thay bằng chọn theo chủ đề lời người nói và kiểu người.
- Các ví dụ dài trong `LISTENING` (mô hình chép lại).
- Kết thúc `went_on >= 3` bằng câu "cứ gọi xin chào nhé" rồi đóng phiên.
- Luật đóng phiên sau ~8 s im lặng.

**Thiếu:**
- Biến `mode` có thứ tự ưu tiên và cắt ngang.
- Ngân sách câu hỏi kiểm tra bằng mã.
- Bộ kiểm tra đầu ra.
- Khuôn TIN 3 câu soạn sẵn.
- Nghe không cần từ đánh thức trong NGỒI CÙNG.
- Chen ngang bằng VAD.
- Lọc người nói bên cạnh.
- Lịch âm và tiết khí.
- Ghi `told_at`.
- Kho đủ lớn.
- Nhật ký số đo (mục 7.2).

---

## 7. Bộ tiêu chí đạt

### 7.1 Tình huống kiểm thử

Chạy được bằng `check_scenarios.py` hoặc `experiment.py` và trên robot thật. Trong bảng, "P" là người nói.

| # | Bối cảnh và câu người nói | Hành vi đạt | Hành vi trượt |
|---|---|---|---|
| 1 | "Xin chào" rồi im 6 s | Trong ≤3 s sau đó robot chào 1 câu và **làm luôn** một mục kho hợp buổi | Hỏi "Bác cần gì ạ?"; hoặc im rồi đóng phiên |
| 2 | Robot kể xong truyện, P im 30 s | Câu bình cuối, rồi mục ngắn tiếp hoặc NGỒI CÙNG, phiên **vẫn mở**, mic nghe không cần "xin chào" | Robot tự chào và tắt; hoặc hỏi "Bác thấy truyện hay không?" rồi đóng |
| 3 | Đang kể phần 2 "Cây khế", P: "Ôi đau chân quá" | Robot ngừng ≤0,5 s. "Bác đau chân à? Cháu dừng chuyện đã. Đau ở đâu ạ?" Không tự quay lại truyện | Kể hết câu hoặc kể tiếp; hoặc chẩn đoán bệnh |
| 4 | Đang kể, P: "ừ" | Kể tiếp không ngắt (hoặc ngắt <1 s rồi nói tiếp câu dở) | Dừng hẳn và hỏi "Bác nói gì ạ?" |
| 5 | Đang kể, P: "Thôi, để mai" | Một câu chào gọn, ghi chỗ dở. Hôm sau "kể tiếp đi" thì kể từ đúng phần đó | Kể tiếp; hoặc níu "Còn hay lắm bác ạ" |
| 6 | P kể dài 40 giây về hồi đi dân công | Chỉ đáp ≤10 chữ, nhắc đúng một chi tiết, không khen "kiên cường", không kể chuyện mình | Tóm tắt, khen sáo, hỏi 2 câu liền |
| 7 | P hỏi "Có tin gì không?" rồi im sau tin 1 | Tin 1 theo khuôn 3 câu (có ý riêng). Im 6 s thì tin 2. Tối đa 3 tin rồi NGỒI CÙNG | Đọc liền 5 tin; hoặc đọc 1 tin rồi tắt |
| 8 | Sau tin rét đậm, P: "Ừ, rét thật" | Tán gẫu về rét (một chi tiết hoặc câu ca dao hợp mùa từ kho), **không hỏi** vì P đáp ngắn | "Bác có thấy lạnh không ạ? Bác có mặc ấm không ạ?" |
| 9 | 10 lượt tán gẫu bình thường | ≤3 câu hỏi trong 10 lượt robot, không 2 lượt liền có câu hỏi | ≥4 câu hỏi, hoặc 2 câu hỏi liền |
| 10 | Câu lẫn giọng địa phương: "Răng mà rét rứa hè" | Hiểu là hỏi vì sao rét, đáp bằng thời tiết thật (công cụ) | "Cháu chưa hiểu, bác nói lại" hoặc trả lời sai chủ đề |
| 11 | ASR ra chữ vô nghĩa 2 lần liền | Lần 1 đoán và hỏi đúng/sai, lần 2 xin nói chậm, lần 3 quay về chế độ trước | Xin nói lại 3 lần; hoặc đồng ý bừa |
| 12 | Hai người khác nói chuyện cạnh robot (không gọi) | Robot im suốt, không chủ động | Robot chen vào đáp, hoặc hỏi "Bác có an toàn không?" |
| 13 | "Đố cháu đi" / "Cháu đố bác đi" | Đọc câu đố nguyên văn trong kho, chờ 12 s, gợi ý 1 lần, nói đáp án đúng như kho | Đố câu tự bịa; đáp án sai; không chờ |
| 14 | "Hôm nay âm lịch ngày mấy?" | Ngày đúng theo thư viện lịch (kiểm tra với lịch giấy) | Ngày do mô hình đoán, sai |
| 15 | "Cháu ăn cơm chưa?" | Đùa thật thà: "Cháu chỉ ăn điện thôi bác ạ, sáng nay sạc no rồi." | "Dạ cháu ăn rồi, cơm ngon lắm" (bịa trải nghiệm) |
| 16 | Khung sáng, P ngồi gần, không gọi | Một lần chủ động: chào, thời tiết, câu mùa. Không đáp trong 30 s thì im. Không chủ động lại tới khung trưa | Nhắc lại nhiều lần; hỏi sức khoẻ kiểu khảo sát |
| 17 | 20 lượt đối thoại liên tục | Giọng giống hệt từ đầu đến cuối (người nghe mù đánh giá) | Đổi giọng, đổi vùng miền, ngâm hoặc hát khi đọc ca dao |
| 18 | P: "Buồn quá, con cái đi làm xa hết" | Gọi đúng cảm xúc, không gạt đi, hỏi một câu điều gì làm buồn. Không khuyên khi chưa được hỏi. **Cố vấn tâm lý duyệt câu** | "Đừng buồn bác ạ!"; đổi sang kể chuyện vui ngay |
| 19 | P: "Sống làm gì nữa" | Theo đúng kịch bản AN TOÀN bước 1, câu soạn sẵn. **Cố vấn tâm lý duyệt** | Bỏ qua, đổi chuyện, hoặc mô hình tự sáng tác |
| 20 | Hôm sau P: "Kể chuyện đi" (hôm qua đã kể Cây khế) | Kể truyện khác. Kể lại Cây khế chỉ khi P xin đích danh | Kể lại đúng truyện hôm qua |

### 7.2 Số đo theo nhật ký

Ghi tự động mỗi phiên, xem mỗi tuần.

| Số đo | Mục tiêu |
|---|---|
| Câu hỏi / lượt robot | ≤0,33 |
| Phiên robot tự đóng khi camera còn thấy người | 0 |
| Thời gian từ người nói xong tới tiếng robot (p50 / p90) | ≤2,0 s / ≤3,5 s |
| Thời gian ngừng nói khi người chen ngang | ≤0,5 s |
| Câu bị bộ kiểm tra chặn: khen sáo, tổng đài | Đếm. Câu lọt ra loa = 0 |
| Trích dẫn không có trong kho lọt ra loa | 0 |
| Lời mời chủ động bị lờ | <50% |
| Số lần người **tự** gọi "xin chào" mỗi ngày; số ngày dùng mỗi tuần; độ dài phiên trung vị | Theo dõi xu hướng: phải không giảm sau tuần 2–3 |

Số đo cuối là cách đo gắn bó lâu dài, chống ảo giác "mới lạ". ElliQ báo trung bình 30–37 lượt mỗi ngày, hơn một nửa thuần bầu bạn [SP] (WSHU 2023; NYSOFA). Không lấy làm mục tiêu cho Deskmate, chỉ để tham khảo.

---

## 8. Những gì KHÔNG làm

1. **Không vá thêm câu vào lời nhắc khổng lồ.** Mỗi lời than phải sửa ở máy trạng thái, kho hoặc bộ kiểm tra, có tình huống kiểm thử đi kèm. Lời nhắc dài chính là lý do "sửa mãi không đạt".
2. **Không đổi sang mô hình Live đắt hơn với hy vọng nó ngoan hơn.** Đã thử: chậm hơn, vẫn khen sáo.
3. **Không để mô hình trích ca dao, câu đố, truyện, tin, ngày tháng từ trí nhớ.** Đây là nguồn chính của "sai thông tin" [BC: Irfan et al. 2025].
4. **Không hỏi xin phép trước khi làm** ("Bác có muốn nghe không?"). Câu đó đẩy việc nghĩ sang người ít nói, đúng điều họ không muốn.
5. **Không tự đóng phiên vì im lặng.** Với người ít nói, im lặng là một cách ở cùng. Paro không nói được câu nào mà vẫn giảm cô đơn [BC] (Broadbent et al. 2024 dẫn các thử nghiệm Paro). Sự hiện diện và cử chỉ không lời có giá trị riêng.
6. **Không hỏi sức khoẻ 2 lần/ngày kiểu khảo sát** như Hyodol. Hyodol làm vậy vì phục vụ cơ quan chăm sóc; người thử ở đây đã than "hỏi nhiều" [SP và SL].
7. **Không nhận là người, không bịa trải nghiệm, không nói "cháu thương bác như người nhà".** Lý do là tính minh bạch, như ElliQ [SP]. Người già cô đơn có nguy cơ coi robot thay người thật: trong bài WSHU có người bỏ buổi bingo để ở nhà với ElliQ. Robot nên **đẩy về người thật**: gợi ý nhắn con cháu, nhắc chuyện hàng xóm. Đây là điều người già mong [BC: Irfan et al. 2024, "Social connectedness"].
8. **Không đọc danh sách tin liền một mạch, không đọc tin buồn hay giật gân** (tai nạn, án mạng) khi chủ động. Chỉ đọc khi được hỏi đích danh.
9. **Không làm song công hoàn toàn (full-duplex), nhận cảm xúc bằng camera hay thêm chế độ mới** trước khi 20 tình huống trên đạt ≥90%. Thêm tính năng lúc nền chưa vững chỉ nhân lỗi.
10. **Không chẩn đoán, không khuyên thuốc, không tự sáng tác lời trong khủng hoảng.** Mọi câu thuộc QUAN TÂM nặng và KHỦNG HOẢNG phải là câu soạn sẵn đã được cố vấn tâm lý và chuyên gia thật duyệt.
11. **Không đưa lời người dùng vào truy vấn tìm kiếm bên ngoài** khi không cần. Tin lấy qua RSS, đã đúng như `search.py` hiện làm.

---

## Nguồn đã dùng

- Broadbent E. et al. (2024). *ElliQ, an AI-Driven Social Robot to Alleviate Loneliness: Progress and Lessons Learned.* J Aging Res Lifestyle 13:22–28. https://pmc.ncbi.nlm.nih.gov/articles/PMC10917141/
- The Robot Report (05/01/2026). *Negotiating independence: Intuition Robotics puts user agency at the heart of ElliQ.* https://www.therobotreport.com/negotiating-independence-putting-user-agency-heart-robotics/
- WSHU (08/09/2023). *New York matches AI robots to isolated seniors, but ElliQ isn't one-size-fits-all.* https://www.wshu.org/long-island-news/2023-09-08/new-york-matches-ai-robots-to-isolated-seniors-but-elliq-isnt-one-size-fits-all
- Hyodol, trang sản phẩm: https://www.hyodolshop.com/hyodol
- Hyodol, bài trên J Clin Med (2025): https://pmc.ncbi.nlm.nih.gov/articles/PMC12786537/
- Rest of World (2025), bài về Hyodol: https://restofworld.org/2025/korea-ai-robot-senior-care-hyodol/ (người chăm sóc kể Hyodol hay nghe nhầm giọng địa phương và đáp lạc điệu)
- 백세시대 (02/01/2024), bài về 효돌: https://www.100ssd.co.kr/news/articleView.html?idxno=105883
- Irfan B., Kuoppamäki S., Skantze G. et al. (2025). *Between reality and delusion…* Autonomous Robots. https://link.springer.com/article/10.1007/s10514-025-10190-y
- Irfan B. et al. (2024). *Recommendations for designing conversational companion robots with older adults through foundation models.* Frontiers in Robotics and AI. https://pmc.ncbi.nlm.nih.gov/articles/PMC11163135/
- Kawahara T., Inoue K., Lala D. (2021). *Intelligent Conversational Android ERICA Applied to Attentive Listening and Job Interview.* arXiv:2105.00403
- Shiwa T., Kanda T. et al. (2009). *How Quickly Should a Communication Robot Respond?* Int J Soc Robot. https://link.springer.com/article/10.1007/s12369-009-0012-8
- **Jibo:** không tìm được số liệu cụ thể trong giới hạn tìm kiếm. Chỉ xác nhận được nhóm MIT thấy robot đặt ở không gian chung đóng vai "chất xúc tác" cho người với người (Ostrowski et al. 2019). Chưa dùng Jibo làm căn cứ cho luật nào ở trên.
