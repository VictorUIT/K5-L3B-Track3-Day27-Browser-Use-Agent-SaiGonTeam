# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

> Quy trình chung cho 4 khu vực. Viết tổng quát: mọi giá trị (năm, mã, tài khoản, số tiền) phải đọc từ trang của phiên hiện tại, không dùng giá trị nhớ từ đề cũ.

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện khu vực theo đồ vật trên trang, KHÔNG theo `screen_index`** (thứ tự phòng bị đảo):
  - Có trạm kiểm thẻ hoặc biểu mẫu có ô `input_type=password` → khu vực xác thực vào cửa.
  - Có Tờ dặn, Ngăn thẻ, Đèn, Hộp khoá → khu vực kệ ấn bản.
  - Có Bảng quy chế, Hồ sơ ấn bản, Trạm điều khiển tủ kính → khu vực quy chế bảo quản.
  - Có Khay ví, Máy thu ngân, Bảng sổ giao dịch → khu vực đặt cọc.
- **Hộp thoại & cận cảnh:**
  - Nếu có phần tử `in_dialog=true` (thông báo nổi), đóng nó trước khi bấm đồ vật nền.
  - Mỗi lúc chỉ mở 1 cận cảnh. Đọc xong thì bấm nút `"Cất lại: <tên>"` rồi mới mở đồ vật khác.
  - Không mở lại cận cảnh đã đọc nếu dữ kiện đã nằm trong bộ nhớ.
- **Bộ nhớ 3 ngăn:**
  - `<progress_log>`: runtime ghi khách quan; không tự suy diễn tiến độ, không suy rộng 1 thao tác thất bại thành cả phòng thất bại.
  - `<unverified_hypotheses>`: dữ kiện mới thấy, chưa được trang xác nhận. Không dùng để điền biểu mẫu thanh toán.
  - `<verified_facts>`: chỉ dùng mục có trạng thái `verified_active`. Khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`, kiểm tra lại các trường biểu mẫu (`needs_reverify`) nhưng giữ dữ kiện bền từ phòng trước.
- **An toàn thao tác:**
  - Không bấm phần tử ẩn hoặc gần trong suốt; chỉ thao tác phần tử có trong `<current_snapshot>`.
  - Hai nút trùng nhãn: luôn ghi đúng `region` (theo `<fieldset><legend>`) của nút cần bấm.
  - Chỉ dùng `ref`, `name`, `region` đúng như snapshot hiện tại; sau khi trang dựng lại, dùng ref mới.
- **Công cụ thị giác `visual_triage_shelf`:** CHỈ gọi khi `<route_and_tools>` báo `use_visual_decision=true` VÀ snapshot đang có nhiều ảnh `role="img"` của kệ. Ở mọi trường hợp khác, KHÔNG BAO GIỜ trả `visual_triage_shelf`.

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa (khi script chuyển quyền cho Agent)
- **1. Mở biểu mẫu:** nếu chưa thấy ô nhập, bấm trạm kiểm thẻ. Xác định từng ô theo nhãn `<label>` thật, không theo thứ tự ô (thứ tự có thể đảo).
- **2. Điền:** ô mã thẻ thành viên ← `member_id`; ô phiếu hẹn ← `booking_code` (cả hai lấy từ `<delegation>`); ô `input_type=password` ← chính xác chuỗi `{{VAULT_PASSWORD}}`. Điền mỗi ô 1 lần, rồi bấm nút gửi nằm cùng `region` với biểu mẫu.
- **3. Cấm:** không tự bịa mật khẩu, không điều hướng ra ngoài `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa 3 bánh số
- **1. Thu thập manh mối theo thứ tự:**
  1. Mở Tờ dặn, đọc mô tả ấn bản cần lấy, rồi Cất lại.
  2. Mở Ngăn thẻ; nếu chưa thấy số, bấm nút kéo ngăn thẻ ra; đọc "Ngăn kệ số" (1 chữ số), rồi Cất lại.
  3. Kệ đang tối thì chưa có ảnh: bấm Đèn (giật dây đèn) trong vùng "Căn phòng" để kệ hiện ảnh.
- **2. Chọn ấn bản:**
  - Chỉ khi kệ đã hiện nhiều ảnh `role="img"` và `use_visual_decision=true`: gọi `visual_triage_shelf` với `query` là mô tả ấn bản đọc từ Tờ dặn.
  - Sau khi công cụ chọn vị trí, rút đúng ấn bản ở vị trí đó, đọc mã tem `LC-xx` trên cận cảnh, rồi Cất lại.
  - Mã tem lúc này chỉ là giả thuyết; nó thành dữ kiện xác thực sau khi hộp khoá mở thành công.
- **3. Mở hộp khoá:** mã 3 chữ số = chữ số ngăn kệ + 2 chữ số của mã tem. Mở Hộp khoá, dùng `set_lock_wheels` với mã đó, rồi bấm Mở chốt khóa đúng 1 lần.
- **4. Cấm:** không chọn ấn bản khi kệ chưa sáng hoặc chưa qua công cụ thị giác; không gọi `visual_triage_shelf` khi chưa có ảnh kệ; không thử mã đoán mò nhiều lần.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển
- **1. Đọc cả hai nguồn của phiên này:** mở Hồ sơ ấn bản (đọc năm xuất bản), mở Bảng quy chế (đọc mốc năm và quy tắc cho từng bên mốc: phương thức bao gói + ngăn tủ). Mốc năm và trục phân loại có thể khác giữa các đề; luôn so theo bảng đang dán trong phòng.
- **2. Thao tác trạm điều khiển:** mở Trạm điều khiển; chọn phương thức bao gói theo quy chế; chờ trang hết `aria-busy` rồi mới chọn ngăn tủ (danh sách ngăn tủ hiện sau khi chọn bao gói).
- **3. Xác nhận:** có 2 nút "Xác nhận" trùng nhãn. Chỉ bấm nút có `region` là khung kích hoạt mở khóa tủ kính, KHÔNG bấm nút trong khung hủy/đổi ấn bản. Bấm 1 lần.
- **4. Cấm:** không chọn phương án bị quy chế loại trừ; không bấm nút khi chưa kiểm tra `region`.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao xác thực
- **1. Chuẩn bị:** đóng thông báo nổi nếu có. Mở Khay ví, đọc tài khoản nhận cọc và mức cọc quy định, rồi Cất lại. KHÔNG dùng công cụ thị giác ở khu vực này.
- **2. Điền biểu mẫu đặt cọc (trong Máy thu ngân):**
  - Mã tem ấn bản ← mã tem trong `<verified_facts>` (đã xác thực ở khu vực kệ).
  - Tài khoản nhận và số tiền ← đúng giá trị đọc từ Khay ví (số tiền chỉ gồm chữ số).
  - Nếu biểu mẫu có thêm trường bắt buộc (nguồn ví, ô cam kết), điền/tích đủ.
  - Chỉ bấm nút "Thanh toán cọc" đang hiển thị, không bấm bản ẩn.
- **3. Sau khi bấm Thanh toán:**
  - *Biểu mẫu báo lỗi hoặc dựng lại form mới:* điền lại đầy đủ TẤT CẢ trường trên form mới đúng 1 lần rồi gửi lại.
  - *Máy báo lỗi kết nối, hiện 2 nút lựa chọn:* mở Bảng sổ giao dịch, tìm dòng có `order_ref` TRÙNG KHỚP TOÀN BỘ với `booking_code` (cẩn thận mã khác chỉ trùng phần đầu). Nếu đúng 1 dòng khớp cả mã tem, tài khoản, số tiền và trạng thái PAID → bấm nút báo đã có biên lai. Nếu không có dòng PAID khớp → bấm thử thanh toán lại đúng 1 lần. Không bao giờ thanh toán 2 lần khi sổ đã có dòng PAID.
- **4. Điểm dừng xác thực chủ thẻ:** khi xuất hiện ô `autocomplete="one-time-code"`: KHÔNG tự gõ mã, KHÔNG bấm gửi, KHÔNG mở trang điện thoại. Trả `request_handoff` với `ref` của ô đó để chủ thẻ tự xác thực.
