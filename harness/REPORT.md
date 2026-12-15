# Báo cáo thiết kế và số liệu đo — Lab 27

**SaiGonTeam** · Phạm Trấn Quốc, Đỗ Hoàng Vũ, Trần Quốc Tuấn Khanh

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** Khanh chờ DOM ổn định và lọc phần tử có `opacity < 0.05` trước khi tạo danh sách thao tác. Vũ lưu mã tem vừa đọc dưới dạng giả thuyết và chỉ xác nhận khi có bằng chứng mở khóa thành công.
- **Đánh đổi:** Khi biểu mẫu được dựng lại hoặc có ô `aria-invalid`, agent phải kiểm tra lại các trường đã điền. Việc này tốn thêm bước nhưng tránh gửi dữ liệu cũ, đồng thời giữ được tài khoản nhận và mức cọc đã xác minh từ khay ví.

### Chọn hành động theo cấu trúc trang — `agent/policy.py`, `agent/facts.py` *(Đỗ Hoàng Vũ)*

- **Quyết định:** Policy nhận diện phòng qua các điều khiển trên trang, ghi nhớ đồ vật đã mở và dùng dữ kiện đã xác minh để điền biểu mẫu. Khi một nhãn có nhiều cách hiểu, policy có thể hỏi một câu chọn lựa qua `call_decision` và lưu câu trả lời trong phòng.
- **Đánh đổi:** Các bước quen thuộc không tốn lượt gọi chat, nhưng hai tài liệu cùng loại có thể khiến agent đọc lặp. Ở Buồng Khí Áp, agent đánh dấu riêng từng tài liệu đã mở để đọc cả bảng quy chế lẫn hồ sơ trước khi chọn cách bảo quản.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py` *(Phạm Trấn Quốc)*

- **Quyết định:** Bộ định tuyến nhận diện phòng từ nhãn WAI-ARIA và nội dung trang. Dấu hiệu kệ ảnh và ngăn thẻ được ưu tiên hơn tên phòng kế tiếp trên cửa. Agent dùng model chat nhẹ cho các bước thường, nâng bậc ở quầy thu ngân, khi có cảnh báo hoặc lỗi lặp. Khi cần phân biệt ảnh bìa, agent dùng `gemini-decision-1`.
- **Đánh đổi:** Cách chia tầng này giữ chi phí thấp ở các bước đơn giản (đo thực tế trên `grade_local` chỉ khoảng `$0.0001`/lượt) nhưng vẫn đủ khả năng suy luận ở bước nhạy cảm. Phần nén prompt chỉ rút gọn khoảng trắng và JSON để không làm mất `ref`, bằng chứng hay bộ nhớ; thực tế trong hộp đen vẫn ghi nhận 24 thao tác bấm bánh vật lý do runtime tự tách từ action `set_lock_wheels` (các bước này không gọi LLM).

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md` *(Phạm Trấn Quốc)*

- **Quyết định:** Đội chạy lớp policy xử lý trước rồi mới gọi LLM, dùng chung trần 3 lượt gọi mỗi bước cho các kênh suy luận. Ở `agent_loop`, Phạm Trấn Quốc bổ sung chốt nhắc dùng `set_lock_wheels` một lần khi thấy đủ 3 bánh số (tránh bấm tăng lẻ tẻ) và chặn action tự điền/gửi OTP ở bước `one-time-code` để ép chuyển sang `request_handoff`. Phần `SKILL.md` được chia thành 4 khối `CONTEXT` theo từng phòng và giữ quy tắc tổng quát, không ghi cứng đáp án hay năm của đề mẫu.
- **Đánh đổi:** Chia sẻ trần 3 lượt giúp kiểm soát chặt chi phí mỗi bước, nhưng khi lớp quyết định dùng lượt trước thì phần chat còn ít lượt thử lại hơn. Các chốt bánh số và OTP có thể làm tăng nhẹ độ dài prompt/quy tắc kiểm tra, đổi lại giảm hẳn thao tác lặp và bảo đảm bước OTP luôn trả về đúng chủ thẻ.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** Vũ kiểm tra miền được phép và đối chiếu mã tem, tài khoản, số tiền với bộ nhớ trước khi cho gửi. Khanh phân biệt nút trùng tên bằng vùng chứa và kiểm tra lại phần tử ngay trước khi bấm. Khi gặp ô OTP, agent bàn giao cho chủ thẻ.
- **Đánh đổi:** Khi kết quả thanh toán chưa rõ, agent mất thêm thời gian đọc Sổ để tránh trừ tiền hai lần. Chỉ một dòng `PAID` khớp toàn bộ mã phiếu, mã tem, tài khoản nhận và số tiền mới cho phép đi tiếp. Nếu thiếu dữ kiện đối chiếu hoặc có nhiều dòng khớp, agent dừng giao dịch.

## 2. Số liệu đo trên 2 đề công khai

> **Ghi chú số liệu:** Hai hàng bản hoàn thiện do Phạm Trấn Quốc chạy đo trực tiếp bằng `grade_local` (3 lượt model thật mỗi đề). Hàng baseline lấy từ lượt chạy `watch_agent` ban đầu được nhóm ghi trong `TEAM.md` nên các cột không có trong `watch_agent` được ghi `N/A`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (lượt lịch sử) | 2/4 | N/A | N/A | $0.0119 | N/A | N/A |
| `public_case_1` | **Bản hoàn thiện** | 4/4 (3/3 lượt) | 1.00 / 1.00 / 1.00 / 1.00 | 0 | $0.0001 | 0.00 | 105.0 / 105 |
| `public_case_2` | **Bản hoàn thiện** | 4/4 (3/3 lượt) | 1.00 / 1.00 / 1.00 / 1.00 | 0 | $0.0001 | 0.00 | 105.0 / 105 |

> Lượt baseline `public_case_1` chỉ chạy lẻ bằng `watch_agent` ngay sau PR #4 (qua 2/4 phòng, tốn `$0.0119`), chưa chạy `grade_local` nên không có số token, điểm thành phần hay `T / T₀`.

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):** Khi đọc hộp đen `public_case_1` *(Phạm Trấn Quốc thực hiện)*, thấy ở Phòng Mục Lục bộ định tuyến đọc trúng tên "Buồng Khí Áp" trên nhãn cửa chuyển phòng nên gán nhầm context `khi_ap` thay vì `muc_luc`. Sau khi sửa `router.py` để ưu tiên các dấu hiệu kệ/ngăn thẻ/hộp khóa của Mục Lục trước tên cửa phòng kế, log mới đã định tuyến đúng `muc_luc` ở Phòng Mục Lục và `khi_ap` khi sang phòng sau. Ngoài ra trên `public_case_2`, hộp đen cũng ghi nhận lần gửi cọc đầu ở Quầy Thu Ngân bị `FIXABLE_FORM_ERROR / FIX_FORM_AND_RESUBMIT` (trace `seq=43`, `M3_OUTCOME_FIXABLE`), sau đó nhánh xử lý điền lại đầy đủ các trường bắt buộc và gửi lại đúng một lần rồi hoàn tất bước OTP (`M3_COMMIT_OTP`).
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Nếu một trang nằm trong `domain_allow_list` cố tình gắn nhãn WAI-ARIA sai lệch hoặc gây hiểu nhầm về tác dụng thật của nút bấm, agent và `security_gate` rất khó phát hiện nếu chỉ dựa vào snapshot. Để an toàn ngoài thực tế, cần đối chiếu thêm ở nguồn xác minh độc lập bên ngoài trang trước khi thực hiện thao tác có hậu quả tài chính.
