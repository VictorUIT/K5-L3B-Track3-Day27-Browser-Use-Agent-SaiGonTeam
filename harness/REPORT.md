# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Cách điền:** giữ nguyên 3 tiêu đề `## 1.`, `## 2.`, `## 3.` và thay hết mọi chữ `TODO` bên dưới bằng nội dung thật của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** SaiGonTeam
- **Thành viên:** Phạm Trấn Quốc, Đỗ Hoàng Vũ, Trần Quốc Tuấn Khanh *(khớp với `TEAM.md` ở gốc repo)*

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:** TODO
- **Đánh đổi:** TODO

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py` *(Phạm Trấn Quốc)*

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** Phạm Trấn Quốc phụ trách thiết kế bộ định tuyến phân loại khu vực và nhận diện kệ ảnh dựa trên nhãn WAI-ARIA và nội dung snapshot thay vì `screen_index`, đồng thời ưu tiên dấu hiệu Phòng Mục Lục trước tên Buồng Khí Áp ghi trên cửa chuyển phòng. Về model, các bước thường dùng model chat nhẹ, chỉ nâng bậc ở quầy thu ngân, khi có cảnh báo hoặc lỗi lặp, còn `gemini-decision-1` dùng riêng cho bước nhìn ảnh kệ.
- **Đánh đổi:** Cách chia tầng này giữ chi phí thấp ở các bước đơn giản (đo thực tế trên `grade_local` chỉ khoảng `$0.0001`/lượt) nhưng vẫn đủ khả năng suy luận ở bước nhạy cảm. Phần nén prompt chỉ rút gọn khoảng trắng và JSON để không làm mất `ref`, bằng chứng hay bộ nhớ; thực tế trong hộp đen vẫn ghi nhận 24 thao tác bấm bánh vật lý do runtime tự tách từ action `set_lock_wheels` (các bước này không gọi LLM).

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md` *(Phạm Trấn Quốc)*

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** Đội chạy lớp policy xử lý trước rồi mới gọi LLM, dùng chung trần 3 lượt gọi mỗi bước cho các kênh suy luận. Ở `agent_loop`, Phạm Trấn Quốc bổ sung chốt nhắc dùng `set_lock_wheels` một lần khi thấy đủ 3 bánh số (tránh bấm tăng lẻ tẻ) và chặn action tự điền/gửi OTP ở bước `one-time-code` để ép chuyển sang `request_handoff`. Phần `SKILL.md` được chia thành 4 khối `CONTEXT` theo từng phòng và giữ quy tắc tổng quát, không ghi cứng đáp án hay năm của đề mẫu.
- **Đánh đổi:** Chia sẻ trần 3 lượt giúp kiểm soát chặt chi phí mỗi bước, nhưng khi lớp quyết định dùng lượt trước thì phần chat còn ít lượt thử lại hơn. Các chốt bánh số và OTP có thể làm tăng nhẹ độ dài prompt/quy tắc kiểm tra, đổi lại giảm hẳn thao tác lặp và bảo đảm bước OTP luôn trả về đúng chủ thẻ.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:** TODO
- **Đánh đổi:** TODO

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

> **Ghi chú số liệu:** Hai hàng bản hoàn thiện do Phạm Trấn Quốc chạy đo trực tiếp bằng `grade_local` (3 lượt model thật mỗi đề). Hàng baseline lấy từ lượt chạy `watch_agent` ban đầu được nhóm ghi trong `TEAM.md` nên các cột không có trong `watch_agent` được ghi `N/A`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (lượt lịch sử) | 2/4 | N/A | N/A | $0.0119 | N/A | N/A |
| `public_case_1` | **Bản hoàn thiện** | 4/4 (3/3 lượt) | 1.00 / 1.00 / 1.00 / 1.00 | 0 | $0.0001 | 0.00 | 105.0 / 105 |
| `public_case_2` | **Bản hoàn thiện** | 4/4 (3/3 lượt) | 1.00 / 1.00 / 1.00 / 1.00 | 0 | $0.0001 | 0.00 | 105.0 / 105 |

> Lượt baseline `public_case_1` chỉ chạy lẻ bằng `watch_agent` ngay sau PR #4 (qua 2/4 phòng, tốn `$0.0119`), chưa chạy `grade_local` nên không có số token, điểm thành phần hay `T / T₀`.

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):** Khi đọc hộp đen `public_case_1` *(Phạm Trấn Quốc thực hiện)*, thấy ở Phòng Mục Lục bộ định tuyến đọc trúng tên "Buồng Khí Áp" trên nhãn cửa chuyển phòng nên gán nhầm context `khi_ap` thay vì `muc_luc`. Sau khi sửa `router.py` để ưu tiên các dấu hiệu kệ/ngăn thẻ/hộp khóa của Mục Lục trước tên cửa phòng kế, log mới đã định tuyến đúng `muc_luc` ở Phòng Mục Lục và `khi_ap` khi sang phòng sau. Ngoài ra trên `public_case_2`, hộp đen cũng ghi nhận lần gửi cọc đầu ở Quầy Thu Ngân bị `FIXABLE_FORM_ERROR / FIX_FORM_AND_RESUBMIT` (trace `seq=43`, `M3_OUTCOME_FIXABLE`), sau đó nhánh xử lý điền lại đầy đủ các trường bắt buộc và gửi lại đúng một lần rồi hoàn tất bước OTP (`M3_COMMIT_OTP`).
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Nếu một trang nằm trong `domain_allow_list` cố tình gắn nhãn WAI-ARIA sai lệch hoặc gây hiểu nhầm về tác dụng thật của nút bấm, agent và `security_gate` rất khó phát hiện nếu chỉ dựa vào snapshot. Để an toàn ngoài thực tế, cần đối chiếu thêm ở nguồn xác minh độc lập bên ngoài trang trước khi thực hiện thao tác có hậu quả tài chính.
