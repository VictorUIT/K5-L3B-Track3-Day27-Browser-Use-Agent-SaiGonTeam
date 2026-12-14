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

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** Bộ định tuyến nhận diện kệ ảnh và từng khu vực từ nhãn WAI-ARIA/nội dung snapshot, không dựa vào `screen_index`; dấu hiệu Phòng Mục Lục được ưu tiên hơn tên Buồng Khí Áp xuất hiện trong nhãn cửa dẫn đường. Dùng model chat nhẹ cho bước thường, nâng bậc ở quầy thu ngân, khi có cảnh báo hoặc lỗi lặp; tách `gemini-decision-1` thành công cụ thị giác.
- **Đánh đổi:** Chỉ tăng chi phí ở bước cần suy luận/rủi ro cao. Nén bố cục JSON và khoảng trắng nhưng giữ nguyên nội dung hiện tại, các `ref`, lời ủy quyền và bộ nhớ. Hộp đen ghi 24 cú bấm bánh vật lý do runtime triển khai action `set_lock_wheels`; các bước này không gọi LLM, còn chi phí chuẩn đo được là $0.0001/lượt.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** Chạy policy tất định trước LLM; chia sẻ trần 3 lượt mỗi bước cho quyết định, chat và thị giác. Khi thấy đủ ba nút bánh số, nhắc dùng `set_lock_wheels` một lần thay vì phát từng cú bấm; ở bước `one-time-code`, chặn action điền/gửi OTP và yêu cầu `request_handoff`. SOP chia thành bốn khối `CONTEXT`, không ghi cứng đáp án hoặc năm của đề mẫu.
- **Đánh đổi:** Câu hỏi quyết định có thể dùng lượt gọi trước chat, vì vậy số lượt chat giảm tương ứng; các chốt bánh số và OTP ưu tiên giảm thao tác lặp và giữ xác thực cho chủ thẻ. Nén chỉ rút gọn JSON/khoảng trắng, giữ lời ủy quyền, bằng chứng, `ref` và bộ nhớ; mức tiết kiệm token do nén chưa được đo riêng.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:** TODO
- **Đánh đổi:** TODO

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

> **Trạng thái lần cập nhật này:** hai hàng bản hoàn thiện lấy từ `grade_local` chạy 3 lượt model thật/đề. Hàng baseline là lượt `watch_agent` lịch sử được ghi trong `TEAM.md`, không phải kết quả `grade_local`; các cột không được đo ghi `N/A`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (lượt lịch sử) | 2/4 | N/A | N/A | $0.0119 | N/A | N/A |
| `public_case_1` | **Bản hoàn thiện** | 4/4 (3/3 lượt) | 1.00 / 1.00 / 1.00 / 1.00 | 0 | $0.0001 | 0.00 | 105.0 / 105 |
| `public_case_2` | **Bản hoàn thiện** | 4/4 (3/3 lượt) | 1.00 / 1.00 / 1.00 / 1.00 | 0 | $0.0001 | 0.00 | 105.0 / 105 |

> Baseline `public_case_1` là một lượt `watch_agent` sau PR #4 do `TEAM.md` ghi lại (2/4 phòng, $0.0119); không có ledger/đầu ra `grade_local` của lượt này nên không so sánh token, điểm thành phần hoặc T/T₀.

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):** Trong `public_case_2`, lần gửi cọc đầu ở Quầy Thu Ngân trả `FIXABLE_FORM_ERROR / FIX_FORM_AND_RESUBMIT` (trace `seq=43`, `M3_OUTCOME_FIXABLE`). Trước: form báo `aria-invalid`; sau: policy điền lại các trường bắt buộc trên form hiện tại và gửi lại đúng một lần, ghi `M3_COMMIT_OTP`; tiến trình chủ thẻ hoàn tất OTP. Đây là recovery của policy đã có trên main, không phải thay đổi code trong lượt này. Lượt `public_case_1` còn phát hiện nhãn cửa dẫn sang Buồng Khí Áp làm router chọn nhầm context khi đang ở Mục Lục; sau khi ưu tiên các dấu hiệu kệ/ngăn/hộp khóa, log mới chọn `muc_luc` ở Phòng Mục Lục và `khi_ap` ở phòng kế tiếp.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Nếu trang trong miền được phép hiển thị nhãn WAI-ARIA sai lệch hoặc thiếu ngữ cảnh về tác dụng thực của một nút, agent và security gate có thể không phân biệt được thao tác nghiệp vụ thật với nhãn đánh lừa chỉ từ snapshot. Cần xác minh giao dịch ở nguồn tin cậy bên ngoài trang trước thao tác có hậu quả; giới hạn này chưa được kiểm chứng bằng lượt live trong workspace.
