"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re
import unicodedata

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

SHELF_MIN_IMAGES = 3  # số ảnh tối thiểu trong cùng một vùng để coi là kệ ảnh


_GENERIC_IMAGE_WORDS = frozenset({
    "an", "ban", "book", "cover", "edition", "image", "item", "photo", "picture",
    "position", "slot", "so", "vi", "tri",
})


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _is_generic_image_name(name: str) -> bool:
    words = re.findall(r"[a-z0-9]+", _fold(name))
    return not any(word not in _GENERIC_IMAGE_WORDS and not word.isdigit() for word in words)


def _is_visual_shelf(refs: list[dict]) -> bool:
    images_per_region: dict[str, list[dict]] = {}
    for ref in refs:
        if ref.get("role") != "img":
            continue
        region = str(ref.get("region") or "").strip()
        if region:
            images_per_region.setdefault(region, []).append(ref)

    return any(
        len(images) >= SHELF_MIN_IMAGES
        and (
            sum(_is_generic_image_name(str(ref.get("name") or "")) for ref in images)
            >= max(3, (len(images) * 3 + 4) // 5)
            or _is_numbered_series(images)
        )
        for images in images_per_region.values()
    )


def _is_numbered_series(images: list[dict]) -> bool:
    """>= SHELF_MIN_IMAGES ảnh cùng vùng có tên chỉ khác nhau ở số thứ tự cuối ("X 1", "X 2", ...).

    Kênh chữ chỉ cho biết vị trí, không mô tả bìa sách: đúng dấu hiệu kệ ảnh, bất kể X là chữ gì
    (đề ẩn có thể đổi "Ấn bản vị trí k" thành "Vật phẩm vị trí k" hay tên khác).
    """
    stems: dict[str, int] = {}
    for ref in images:
        m = re.fullmatch(r"(.*?)\s*\d+", _fold(str(ref.get("name") or "")).strip())
        if m and m.group(1):
            stems[m.group(1)] = stems.get(m.group(1), 0) + 1
    return max(stems.values(), default=0) >= SHELF_MIN_IMAGES


def _context_for(snapshot: Snapshot, refs: list[dict], visual_shelf: bool) -> str | None:
    signals = [str(snapshot.get("text") or "")]
    signals.extend(str(alert) for alert in snapshot.get("alerts") or [])
    signals.extend(str(status) for status in snapshot.get("statuses") or [])
    signals.extend(str(ref.get("name") or "") for ref in refs)
    signals.extend(str(ref.get("region") or "") for ref in refs)
    page = _fold(" ".join(signals))

    if any(term in page for term in (
        "khay vi", "may thu ngan", "so giao dich", "tai khoan nhan coc",
        "thanh toan coc", "bien lai", "one-time-code",
    )):
        return "thu_ngan"
    if visual_shelf or any(term in page for term in (
        "gia trung bay", "hop khoa dong", "ngan the dong", "den ban xanh",
        "phong muc luc",
    )):
        return "muc_luc"
    if any(term in page for term in (
        "buong khi ap", "tu kinh khi ap", "quy che bao quan",
        "tram dieu khien", "phuong thuc bao goi", "ngan tu khi ap",
    )):
        return "khi_ap"
    if any(term in page for term in (
        "tien sanh", "tram kiem the", "ma the thanh vien", "dang nhap nhan sach",
    )) or any(ref.get("input_type") == "password" for ref in refs):
        return "tien_sanh"
    if "ma tem" in page:
        return "muc_luc"
    return None


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model và SOP context từ cấu trúc trang, cảnh báo và trạng thái lỗi; không dùng chỉ số màn."""
    refs = list(snapshot.get("refs") or [])
    visual_shelf = _is_visual_shelf(refs)
    context_id = _context_for(snapshot, refs, visual_shelf)
    has_alert = bool(snapshot.get("alerts")) or any(bool(r.get("aria_invalid")) for r in refs)
    has_cashier = context_id == "thu_ngan"
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    model = cheapest_chat_model()
    reasoning_effort = "low"
    max_output_tokens = 800
    if has_cashier:
        model = "gemini-3.5-flash-lite"
        reasoning_effort = "medium"
        max_output_tokens = 1000
    if has_alert or failures >= 2 or upgrade_requested:
        model = "gemini-3.8-flash"
        reasoning_effort = "medium"
        max_output_tokens = 1200

    if visual_shelf:
        subgoal = "Dùng kênh thị giác để xác định ấn bản theo mô tả trên trang."
        reason = "Nhiều ảnh kệ sách chỉ có nhãn vị trí, cần quyết định thị giác."
    elif has_alert:
        subgoal = "Đọc cảnh báo, xác minh trạng thái trang và chọn bước an toàn tiếp theo."
        reason = "Có cảnh báo hoặc trường biểu mẫu không hợp lệ."
    elif failures >= 2 or upgrade_requested:
        subgoal = "Xem lại bằng chứng hiện tại và xử lý lỗi lặp bằng suy luận mạnh hơn."
        reason = "Nâng bậc sau yêu cầu hoặc nhiều lần thất bại liên tiếp."
    elif has_cashier:
        subgoal = "Đối chiếu dữ kiện và trạng thái giao dịch trước khi tiếp tục."
        reason = "Bước quầy thu ngân cần suy luận thận trọng hơn."
    elif context_id == "khi_ap":
        subgoal = "Đối chiếu hồ sơ vật phẩm với quy chế hiện trên trang."
        reason = "Buồng khí áp có nhiều điều kiện cần đối chiếu."
    else:
        subgoal = "Thực hiện bước giao diện hiện tại dựa trên nhãn và bằng chứng."
        reason = "Dùng model chat nhẹ cho thao tác thông thường."

    return {
        "model": model,
        "reasoning_effort": reasoning_effort,
        "max_output_tokens": max_output_tokens,
        "temperature": None,
        "send_image": False,
        "use_visual_decision": visual_shelf,
        "context_id": context_id,
        "subgoal": subgoal,
        "reason": reason,
    }
