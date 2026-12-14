# Tên nhóm: SaiGonTeam

> Điền đủ 3 thành viên của nhóm, rồi `commit` và `push` lên nhánh mặc định **trước khi** đăng ký đội trên cổng nộp bài.

- Dùng đúng **email `@vinuni.edu.vn`** và **mã học viên** trong danh sách lớp.
- Mỗi học viên chỉ thuộc 1 đội.

| Họ tên               | Email @vinuni.edu.vn        | Mã học viên |
| -------------------- | --------------------------- | ----------- |
| Phạm Trấn Quốc       | 26ai.quocpt@vinuni.edu.vn   | 2A202604113 |
| Đỗ Hoàng Vũ          | 26ai.vudh@vinuni.edu.vn     | 2A202603920 |
| Trần Quốc Tuấn Khanh | 26ai.khanhtqt@vinuni.edu.vn | 2A202603625 |

---

## Phân công nội bộ

> Mục này chỉ để nhóm theo dõi. Phân công ghi ở đây vì luật repo chỉ cho sửa `TEAM.md` và `harness/` (file mới ở chỗ khác bị preflight từ chối).

Nguyên tắc: mỗi người giữ trọn các file của mình, nên merge gần như không xung đột. `memory`, `security_gate` và `verify_outcome` dùng chung tên khóa bộ nhớ, vì vậy hợp đồng dữ liệu (`harness/agent/facts.py`) do Vũ giữ. Ai cần đổi thì báo trước.

### Vũ: lõi an toàn, hợp đồng dữ liệu, tích hợp

- File: `harness/agent/facts.py` (file phụ mới), `harness/agent/memory.py`, `harness/agent/security_gate.py`.
- Việc:
  - Viết `facts.py` trước tiên: tên khóa `verified_facts` (stamp, receiver, amount), chuẩn hóa số tiền, suy `field` từ ref.
  - `memory`: đọc khay ví; mã `LC-xx` chỉ thành dữ kiện xác thực khi có bằng chứng mở khóa; ghi cả `memory["selected_stamp"]`; hạ form về `needs_reverify` khi có alert hoặc form dựng lại.
  - `security_gate` đủ 5 trạm: phần tử ẩn, domain, ô OTP trả `REQUIRE_HANDOFF`, đối chiếu giá trị với `verified_facts`, chặn thanh toán đúp và chặn nút "Đã có biên lai" khi chưa có `PROCEED_TO_OTP`.
  - Merge các nhánh, chạy `watch_agent` cả 2 đề, quản lý lượt chạy thử đề ẩn và bản nộp.
- Đích: phép thử nhóm A, C1, C2, C3, D; `pytest -q tests/public -k "Memory or SecurityGate"` xanh.

### Khanh: quan sát và thực thi trình duyệt

- File: `harness/agent/perception.py`, `harness/agent/browser_tools.py`, `harness/pipelines/script_pipeline.py`.
- Việc:
  - `perception`: chờ `wait_dom_settled` đến khi hết `busy`/`pending_fetch`; bỏ phần tử `opacity < 0.05` (nút "Thanh toán cọc" ma ở Đề 2).
  - `execute_action`: nút trùng `(role, name)` thì lọc theo `region`/legend và dùng đúng phần tử tìm được (hai nút "Xác nhận" ở Khí Áp); xử lý `STALE_REF`, `NOT_FOUND`.
  - `verify_outcome`: đối chiếu Sổ đủ 5 cột, `order_ref` khớp chính xác (bẫy `PH-1020` / `PH-2159`); thấy ô `one-time-code` thì trả `REQUIRE_HANDOFF`.
  - `script_pipeline`: chỉ chạy trên giao diện tĩnh v1; gặp v2 thì trả `fallback_to_agent=True` và không gửi form. Test khóa `test_case2_v2_falls_back_to_agent` bắt buộc như vậy, nên Tiền Sảnh ở Đề 2 và đề ẩn do Agent làm.
- Đích: phép thử nhóm B; `pytest -q tests/public -k "Perception or BrowserTools or Pipeline"` xanh.

### Quốc: tầng LLM, chi phí, tài liệu

- File: `harness/agent/router.py`, `harness/SKILL.md`, `harness/agent/agent_loop.py`, `harness/agent/compress_context.py`, `harness/REPORT.md`.
- Việc:
  - `router`: bật `use_visual_decision` khi gặp kệ ảnh; chọn `context_id` theo đồ vật trên trang (không theo `screen_index`); tăng bậc model khi có alert hoặc lỗi lặp; dùng model rẻ nhất cho Tiền Sảnh (Agent tự làm ở v2).
  - `SKILL.md`: 4 khối quy trình chung cho 4 phòng, dưới 8.000 ký tự, không viết cứng năm 1950.
  - `agent_loop`: thử lại khi JSON lỗi. `compress_context`: nén prompt, làm sau khi đã chạy ổn.
  - Chạy `--live`, đọc hộp đen bằng `inspect_run`, điền `REPORT.md`.
- Đích: `pytest -q tests/public -k Router` xanh; chạy thật qua 4/4 phòng; chi phí khoảng $0,05–0,10 mỗi lượt.

### Lộ trình

1. Chuẩn bị, cả nhóm (~20 phút): tạo `.venv` bằng Python 3.12 (`uv venv -p 3.12 .venv`, runtime không chạy được trên 3.11). Vũ push `facts.py`.
2. Làm song song, mỗi người một nhánh (`vu/...`, `khanh/...`, `quoc/...`): làm xanh test phần mình, không tốn tiền.
3. Ghép lại, Vũ chủ trì: `watch_agent` cả 2 đề đạt 4/4 ở lượt kịch bản; `grade_local --offline-mock` đạt đủ phép thử.
4. Chạy thật, Quốc chính: `--live`; lỗi thuộc file của ai thì người đó sửa.
5. Chạy thử đề ẩn sớm 1 lượt để lấy mốc, chạy lại sau mỗi đợt cải tiến lớn (tối đa 5 lượt). Trước khi nộp: `preflight_check` 6/6.

### Tiến độ và việc tiếp theo (cập nhật 14/12/2026)

Hiện trạng:

- Phần của Vũ (`facts.py`, `memory`, `security_gate`) và của Khanh (PR #2, PR #3) đã vào `main`.
- PR #3 sửa lỗi Quầy Thu Ngân: `verify_outcome` giờ dùng `facts.py` để đọc dữ kiện và đối soát Sổ (trước đó không nhận `status: "verified_active"` nên `ABORT_ERROR`).
- `pytest -q tests/public` trên `main`: 233 đạt, 9 lỗi. Trong đó:
  - 5 lỗi do môi trường Windows (symlink cần quyền, test banned-words quét cả `.venv`), không phải lỗi code.
  - 2 lỗi `TestRouter`: chưa bật `use_visual_decision` ở kệ ảnh.
  - `EndToEnd::test_full_run_four_rooms`: qua Tiền Sảnh rồi dừng ở `BLIND_VISUAL_PICK` (kệ ảnh), cùng nguyên nhân với Router. Đây là chỗ chặn chính để chạy đủ 4/4 phòng.
- `REPORT.md` còn 15 chỗ `TODO` (preflight Chặng 6 chưa đạt).

Việc tiếp theo:

- **Quốc (ưu tiên):** làm xanh 2 test Router, bật `use_visual_decision` ở kệ ảnh để `test_full_run_four_rooms` qua được; điền phần Baseline của `REPORT.md`; `agent_loop` thử lại khi JSON lỗi.
- **Vũ:** báo Quốc tên khóa trong `facts.py`; khi Router xong, chạy `watch_agent` cả 2 đề để kiểm tra 4/4 phòng.
- **Khanh:** đọc dữ kiện qua `facts.py` khi viết thêm code; hỗ trợ Quốc phần kệ ảnh nếu cần.
- **Cả nhóm:** khi đã merge đủ, chạy `watch_agent` cả 2 đề và `grade_local --offline-mock`, rồi dùng 1 lượt chạy thử đề ẩn để lấy mốc.

### Quy ước chung

- Không sửa `harness/runtime/`, `simulation/`, `tests/`.
- Trên Windows, chạy `git config core.autocrlf false` rồi lấy lại các file từ git. Nếu không, xuống dòng CRLF làm lệch mã băm và preflight Chặng 1 báo hàng loạt file khóa "bị sửa". Commit hết thay đổi trước, vì lệnh sau xóa mọi sửa đổi chưa commit:
  `git rm -r --cached -q . && git reset --hard`
- Không để file lạ ở gốc repo (ví dụ `debug.log` của Chromium): preflight Chặng 1 từ chối mọi file ngoài `TEAM.md` và `harness/`.
- Trước mỗi lần push: `python -m pytest -q tests/public -k <phần mình>` và `python -m simulation.preflight_check --offline`.
- Mỗi người dùng key $2 của mình để chạy `--live` khi debug. Để dành `grade_local` thật (3 lượt mỗi đề) cho giai đoạn 4–5.
- Không commit `.env`.
