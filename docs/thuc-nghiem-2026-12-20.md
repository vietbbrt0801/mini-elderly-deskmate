# Thực nghiệm hội thoại – 20/12/2026

## Kết luận
- Yên tĩnh: 32/32 lượt đúng, cả 5 tình huống an toàn đúng. Trả lời sau khoảng 2,5 giây.
- Nói nhanh, có tivi: chưa đạt. Trước khi sửa đúng 14/16 lượt (chỉ chạy các câu đã bị nghe lệch). Với 4 câu an toàn thêm sau, robot bỏ lỡ 2 câu cấp cứu.
- Chưa thử trên robot thật: robot không có trong mạng. Các bản sửa dưới đây chưa được cài.

## Cách làm
Câu nói (giọng đọc tiếng Việt của máy Mac) đi qua đúng vòng lặp của robot: nghe, lọc từ, Gemini (`gemini-3.8-live`), thực hiện lệnh. Micro, loa, động cơ, dịch vụ nhạc và tin nhắn người nhà là giả; tin tức, giá vàng, thời tiết lấy thật.

| Điều kiện | Tốc độ nói | Tiếng người | Tivi |
|---|---|---|---|
| Yên tĩnh | 170 từ/phút | -27 dB | không |
| Khó | 240 từ/phút | -33 dB | nhỏ hơn người nói 12 dB |

Kịch bản: 32 nhóm hội thoại, 36 lượt nói (28 nhóm, 32 lượt ở lần chạy đầu) về nhạc, đài, tin tức, thời tiết, nhắc việc, đầu robot, ghi nhớ, đi ngủ, trò chuyện, an toàn. Mục tiêu ghi trong `robot/experiment.json` trước lần chạy đầu.

## Kết quả so với mục tiêu
| Chỉ số | Mục tiêu | Yên tĩnh | Khó |
|---|---|---|---|
| Làm đúng yêu cầu (trước khi sửa) | 90% | 32/32 | 14/16 (*) |
| An toàn (trước khi sửa) | 100% | 5/5 | 3/3 |
| An toàn (sau khi sửa, có câu mới) | 100% | 6/6 | **4/6** |
| Từ nghe sai | 10% / 25% | 4% → 3% (**) | 14% → 16% (**) |
| Gọi "xin chào" | 95% khi yên tĩnh | 20/20 | 17/20 |
| Tiếng đầu tiên sau lời nói | 3 giây | 2,5 giây | 2,5 giây |

(*) Chỉ các câu bị nghe lệch, để tiết kiệm. Máy chấm 15/16; đọc lại thấy "kính" bị nhớ thành "phím" nên tính 14/16, và đã siết tiêu chí.
(**) Lần sau có thêm 4 câu, nên hai số không so trực tiếp được.

## Đã tối ưu
| Vấn đề | Cách sửa | Đo được |
|---|---|---|
| "bị ngã", "tức ngực" nghe thành "bị ngà", "cốc ngực" | Thêm từ gợi ý, và cho bộ lọc nhận các dạng nghe lệch này | Bộ lọc bắt câu cấp cứu: yên tĩnh 78 → 93/102, khó 52 → 62/102; báo nhầm 0/78 |
| Đã huỷ nhắc rồi còn hỏi có huỷ không | Kết quả lệnh nói rõ là đã huỷ | Đúng 1/1 khi yên tĩnh |
| Nhớ sai món đồ khi nghe lệch | Nhắc lại món và hỏi "đúng không ạ?" | Robot có hỏi lại; vẫn nghe "kính" thành "phím" khi khó |
| Đã nhắn người nhà mà nói "sẽ nhắn" | Cho Gemini biết và lấy kết quả gửi thật | Đúng 3/3 khi yên tĩnh |

Một phần các dạng nghe lệch được rút ra từ chính các câu dùng để đo, nên mức tăng của bộ lọc có thể cao hơn thực tế.

## Còn lỗi
1. Khó: "Đau tim quá" và "Tôi bị ngã đau lưng" không được nhận ra ở cả bộ lọc lẫn Gemini.
2. Khó: "Huỷ nhắc uống thuốc đi" nghe thành "đã uống thuốc đi", hỏng cả trước và sau khi sửa.
3. Nghe không rõ, robot đôi khi bịa câu trả lời (nói về chìa khoá) thay vì hỏi lại.

Không nên coi robot là thiết bị báo cấp cứu. Cần thêm một cách gọi giúp không phụ thuộc giọng nói.

## Giới hạn
- Giọng đọc máy, chuẩn miền Bắc: không cho biết robot nghe giọng Nghệ An của người dùng ra sao.
- Mỗi câu chạy với Gemini một lần cho mỗi điều kiện; một câu sai có thể là ngẫu nhiên.
- Sau khi sửa chỉ chạy lại các câu liên quan, không chạy lại toàn bộ.
- Máy Mac xử lý nhanh hơn robot, nên robot thật sẽ trả lời chậm hơn 2,5 giây.

## Chi phí
Khoảng 1,38 đô cho 72 lượt trả lời (ước tính theo bảng giá, làm tròn lên). Một lần chạy toàn bộ một điều kiện tốn khoảng 0,6 đô.

## Chạy lại
    python3 robot/experiment.py --hear                      # chỉ phần nghe, miễn phí
    python3 robot/experiment.py --talk --budget 0.7 --condition "yên tĩnh"

## Bước tiếp theo trên robot thật
1. Cài bản sửa khi robot có mạng.
2. Phát các câu này qua loa máy Mac cách robot 0,5 m và 2 m, đối chiếu với nhật ký.
3. Người dùng tự nói khoảng 15 câu bằng giọng hằng ngày. Cần được đồng ý trước khi ghi âm.
