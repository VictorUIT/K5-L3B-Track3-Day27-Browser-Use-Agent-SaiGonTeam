"""Lớp giải tất định chạy TRƯỚC LLM trong `run_agent_step` (`harness/agent/policy.py`, module phụ).

Ba tầng, rẻ tới đắt:
  1. Thủ tục (không tốn tiền): mở cận cảnh, đọc chữ, điền form, bấm nút. Không gọi model.
  2. Câu hỏi chọn-một (`gemini-decision-1` qua `ask`, rẻ nhất): chỉ ở chỗ cần hiểu nghĩa mà code không chắc
     (quy chế bảo quản bất kỳ, khung xác nhận đổi tên, nhãn ô lạ, chọn nguồn ví). Có lưu đáp án, không hỏi lại.
  3. Trả `None` -> vòng LLM đầy đủ của `agent_loop` (chỉ khi 2 tầng trên bí).

Chống gãy với đề ẩn (đổi chữ/giao diện, đảo phòng):
  - Nhận diện phòng & đồ vật bằng DẤU HIỆU CẤU TRÚC cố định trong HTML (ô mật khẩu, bánh số khoá, "Ngăn kệ số",
    "— Chọn phương thức —", ô chọn có mã LC-..., ô OTP `one-time-code`, bảng "Mã phiếu / Mã tem"), từ khoá tên
    đồ vật chỉ là lối tắt. Không rõ đồ vật nào là gì -> mở thử từng đồ vật (trừ cửa) và ghi nhớ.
  - Không dùng `screen_index`, id cứng hay đáp án cứng; mọi giá trị điền vào đều là dữ kiện đã kiểm chứng.
  - Cầu chì: lặp 1 thao tác / quá nhiều bước trong phòng -> tắt lớp giải cho phòng đó, nhường LLM.
Mọi thao tác trả về vẫn đi qua `security_gate` như thao tác của LLM.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.agent.facts import (
    CANCEL_RE,
    DECISION_ABORT,
    DECISION_FIX,
    DECISION_PROCEED,
    DECISION_RETRY,
    STAMP_RE,
    active_fact,
    button_kind,
    digits,
    fingerprint,
    fold,
    form_controls,
    infer_field,
    is_invisible,
    is_otp_input,
    private_state,
    same_code,
    verified_amount,
    verified_receiver,
    verified_stamp,
)

Ask = Callable[[str, dict[str, str], str], str]  # (đề bài, {nhãn: mô tả}, hướng dẫn) -> nhãn | ""

ROOM = "Căn phòng"
CLOSE_PREFIX = "cat lai"
MAX_ACTIONS_PER_ROOM = 55
MAX_SAME_ACTION = 3
MAX_ASKS_PER_ROOM = 5

# Lối tắt theo tên đồ vật (bỏ dấu). Sai/thiếu cũng không sao: cấu trúc + khám phá sẽ tìm ra.
HINTS: dict[str, str] = {
    "login": r"kiem the|kiosk|tram the|quet ve|dang nhap|xac thuc",
    "paper_m1": r"to dan|loi dan|ghi chu|thu dan|giay nhan|nhan cua|phieu dan",
    "drawer": r"ngan the|muc luc|hoc tu|chi muc|ngan keo",
    "toggle": r"^den|den ban|bat den|giat day|chieu sang|cong tac",
    "lock": r"hop khoa|o khoa|khoa dong|khoa so|ket sat|\bket\b",
    "paper_m2": r"ho so|ly lich|quy che|quy dinh|noi quy|niem yet",
    "terminal": r"tram dieu khien|tu kinh|khi ap|bang dieu khien|dieu khien",
    "wallet": r"khay vi|vi thanh vien|vi dien tu|vi hoi vien",
    "cashier": r"thu ngan|dat coc|thanh toan|ky quy",
    "ledger": r"so giao dich|nhat ky|so thu|so sach",
}
ROOM_OF_KIND = {
    "login": "lobby",
    "drawer": "catalog", "lock": "catalog", "book": "catalog", "toggle": "catalog",
    "terminal": "chamber",
    "wallet": "cashier", "cashier": "cashier", "ledger": "cashier",
}
ROOM_SIGNS: tuple[tuple[str, str], ...] = (
    ("cashier", r"thu ngan|khay vi|vi thanh vien|so giao dich"),
    ("chamber", r"quy che|ho so an ban|tu kinh|khi ap"),
    ("catalog", r"to dan|ngan the|hop khoa|muc luc"),
    ("lobby", r"kiem the|kiosk|tram the"),
)


# ============================================================================ đọc trang
def _refs(snap: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [dict(r) for r in snap.get("refs") or [] if isinstance(r, Mapping) and not is_invisible(r)]


def _closer(snap: Mapping[str, Any]) -> dict[str, Any] | None:
    return next((r for r in _refs(snap) if fold(r.get("name")).startswith(CLOSE_PREFIX)), None)


def _open_name(snap: Mapping[str, Any]) -> str:
    c = _closer(snap)
    return fold(str(c.get("name")).split(":", 1)[-1]) if c else ""


def _room_buttons(snap: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [r for r in _refs(snap) if r.get("region") == ROOM and r.get("role") == "button"]


def _is_door(r: Mapping[str, Any], snap: Mapping[str, Any]) -> bool:
    """Cửa luôn được dựng SAU đồ vật (nút cuối vùng phòng); tên cửa thường bắt đầu bằng 'Cửa'/'Cổng'."""
    rb = _room_buttons(snap)
    return bool(re.match(r"(cua|cong)\b(?!\s*tac)", fold(r.get("name")))) or (bool(rb) and rb[-1].get("ref") == r.get("ref"))


def _props(snap: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [r for r in _room_buttons(snap) if not _is_door(r, snap)]


def _room_signature(snap: Mapping[str, Any]) -> str:
    return "|".join(sorted(fold(r.get("name")) for r in _room_buttons(snap)))


def _text(snap: Mapping[str, Any]) -> str:
    return str(snap.get("text") or "")


def _body(snap: Mapping[str, Any]) -> str:
    """Chữ của cận cảnh đang mở (sau nút '✕ Cất lại')."""
    t = _text(snap)
    return t.split("Cất lại", 1)[1] if _closer(snap) and "Cất lại" in t else ""


def _alerts(snap: Mapping[str, Any]) -> str:
    return " \n".join(str(a) for a in list(snap.get("alerts") or []) + list(snap.get("statuses") or []) if a)


def _real_options(item: Mapping[str, Any]) -> list[str]:
    return [str(o) for o in item.get("options") or [] if str(o).strip() and not re.match(r"^\W*(chon\b|—|-)", fold(o))]


def _shelf(snap: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Kệ ảnh: >=3 nút cùng khuôn tên, chỉ khác 1 con số (vị trí). Trả {số vị trí: nút}."""
    groups: dict[str, dict[str, dict[str, Any]]] = {}
    for r in _refs(snap):
        if r.get("role") != "button" or r.get("region") == ROOM:
            continue
        name = fold(r.get("name"))
        nums = re.findall(r"\d+", name)
        if len(nums) != 1:
            continue
        groups.setdefault(re.sub(r"\d+", "#", name) + "|" + str(r.get("region")), {})[nums[0]] = r
    best = max(groups.values(), key=len, default={})
    return best if len(best) >= 3 else {}


def _content_kind(snap: Mapping[str, Any]) -> str:
    """Loại cận cảnh đang mở, theo dấu hiệu cấu trúc cố định (không theo tên đồ vật)."""
    if _closer(snap) is None:
        return ""
    refs = _refs(snap)
    body = fold(_body(snap))
    names = [fold(r.get("name")) for r in refs]
    combos = [r for r in refs if r.get("role") == "combobox"]
    if any(str(r.get("input_type") or "").casefold() == "password" for r in refs):
        return "login"
    if any(re.match(r"banh so \d", n) for n in names):
        return "lock"
    if re.search(r"ngan ke so|ngan keo dong con dong kin", body) or any(n.startswith("keo ngan") for n in names):
        return "drawer"
    if any(is_otp_input(r) for r in refs) or any(infer_field(c) == "artifact_stamp" for c in combos):
        return "cashier"
    # Sau khi gửi, cảnh báo biên lai thay thế toàn bộ form của máy thu ngân.
    if any(r.get("role") == "button" and r.get("region") != ROOM
           and button_kind(r, snap) in ("proceed_receipt", "retry_pay") for r in refs):
        return "cashier"
    if any(infer_field(c) in ("package", "cabinet") for c in combos) or any(
            re.search(r"cum dieu khien", fold(r.get("region"))) for r in refs):
        return "terminal"
    if re.search(r"ma phieu\W+ma tem", body):
        return "ledger"
    if re.search(r"the vi thanh vien|muc coc quy dinh", body):
        return "wallet"
    if STAMP_RE.search(_body(snap)) and re.search(r"vi tri \d", body):
        return "book"
    return "paper"


def _structural_room(snap: Mapping[str, Any]) -> str:
    kind = _content_kind(snap)
    if kind in ROOM_OF_KIND:
        return ROOM_OF_KIND[kind]
    if _shelf(snap):
        return "catalog"
    if any(is_otp_input(r) for r in _refs(snap)):
        return "cashier"
    return ""


def _hint_room(snap: Mapping[str, Any]) -> str:
    names = " | ".join(fold(r.get("name")) for r in _props(snap))
    return next((k for k, pat in ROOM_SIGNS if re.search(pat, names)), "")


# ============================================================================ dựng hành động
def _act(kind: str, item: Mapping[str, Any], reason: str, **extra: Any) -> dict[str, Any]:
    a = {"type": kind, "ref": item.get("ref"), "name": item.get("name"), "role": item.get("role"),
         "region": item.get("region", ""), "reason": f"[policy] {reason}"}
    a.update(extra)
    return a


def _click(item: Mapping[str, Any], reason: str, **extra: Any) -> dict[str, Any]:
    return _act("click_ref", item, reason, **extra)


def _giveup(why: str) -> dict[str, Any]:
    return {"type": "_giveup", "reason": why}


# ============================================================================ trạng thái + học đồ vật
def _state(ctx: Mapping[str, Any], snap: Mapping[str, Any]) -> dict[str, Any]:
    memory = ctx.get("memory")
    if not isinstance(memory, dict):
        return {}
    st = private_state(memory).setdefault("policy", {})
    sig = _room_signature(snap)
    if st.get("room_sig") != sig:
        st.clear()
        st.update(room_sig=sig, n=0, last="", same=0, props={}, papers={}, asks={}, n_ask=0)
    return st


def _learn(snap: Mapping[str, Any], st: dict[str, Any]) -> None:
    """Gắn loại cận cảnh vừa mở cho đồ vật vừa bấm; đồ vật bấm mà không mở cận cảnh = công tắc (đèn)."""
    pending = st.pop("pending_prop", "")
    kind = _content_kind(snap)
    if pending:
        st["props"][pending] = kind or "toggle"
    if kind == "paper":
        st["papers"][_open_name(snap)] = _body(snap).strip()[:2500]


def _prop_for(snap: Mapping[str, Any], st: dict[str, Any], kind: str, hint: str = "") -> dict[str, Any] | None:
    props = _props(snap)
    learned = st.get("props", {})
    for r in props:
        if learned.get(fold(r.get("name"))) == kind:
            return r
    pat = HINTS.get(hint or kind)
    if pat:
        for r in props:
            n = fold(r.get("name"))
            if n not in learned and re.search(pat, n):
                return r
    return None


def _click_prop(r: Mapping[str, Any], st: dict[str, Any], why: str) -> dict[str, Any]:
    st["pending_prop"] = fold(r.get("name"))
    return _click(r, why)


def _explore(snap: Mapping[str, Any], st: dict[str, Any], why: str) -> dict[str, Any]:
    """Mở đồ vật chưa biết kế tiếp (không bao giờ bấm cửa)."""
    c = _closer(snap)
    if c is not None:
        return _click(c, f"cất cận cảnh để khám phá đồ vật khác ({why})")
    learned = st.get("props", {})
    for r in _props(snap):
        if fold(r.get("name")) not in learned:
            return _click_prop(r, st, f"mở thử «{r.get('name')}» để tìm chỗ {why}")
    return _giveup(f"đã mở hết đồ vật mà không thấy chỗ {why}")


def _goto(snap: Mapping[str, Any], st: dict[str, Any], kind: str, why: str, hint: str = "") -> dict[str, Any] | None:
    """None nếu cận cảnh loại `kind` đang mở; ngược lại thao tác để tới đó (cất / mở / khám phá)."""
    if _content_kind(snap) == kind and (kind != "paper" or not hint or re.search(HINTS[hint], _open_name(snap))
                                        or st["props"].get(_open_name(snap)) == kind):
        return None
    c = _closer(snap)
    if c is not None:
        return _click(c, f"cất cận cảnh đang mở để {why}")
    p = _prop_for(snap, st, kind, hint)
    if p is not None:
        return _click_prop(p, st, f"mở «{p.get('name')}» để {why}")
    return _explore(snap, st, why)


def _ask(st: dict[str, Any], ask: Ask | None, key: str, prompt: str, choices: dict[str, str], instructions: str) -> str:
    """Hỏi `gemini-decision-1` 1 câu chọn-một (có nhớ); trả nhãn hợp lệ hoặc ""."""
    if key in st["asks"]:
        return st["asks"][key]
    if ask is None or not choices or st.get("n_ask", 0) >= MAX_ASKS_PER_ROOM:
        return ""
    if len(choices) == 1:
        st["asks"][key] = next(iter(choices))
        return st["asks"][key]
    st["n_ask"] = st.get("n_ask", 0) + 1
    try:
        got = str(ask(prompt[:6000], choices, instructions) or "").strip()
    except Exception:  # noqa: BLE001 - hỏi lỗi thì nhường LLM
        got = ""
    label = got if got in choices else next((k for k in choices if fold(k) == fold(got)), "")
    st["asks"][key] = label
    return label


def _guard(st: dict[str, Any], action: dict[str, Any] | None) -> dict[str, Any] | None:
    """Cầu chì: quá nhiều bước / lặp đúng 1 thao tác -> nhường LLM cho phòng này."""
    if action is None or not st:
        return action
    if action.get("type") == "_giveup":
        st.pop("pending_prop", None)
        return None
    key = f"{action.get('type')}|{action.get('name')}|{action.get('region')}|{action.get('value', '')}|{action.get('code', '')}"
    st["same"] = st.get("same", 0) + 1 if st.get("last") == key else 1
    st["last"] = key
    st["n"] = st.get("n", 0) + 1
    limit = 6 if action.get("type") == "wait" else MAX_SAME_ACTION
    if st["n"] > MAX_ACTIONS_PER_ROOM or st["same"] > limit:
        st["disabled"] = True
        return None
    return action


# ============================================================================ Tiền sảnh: đăng nhập
def _lobby(snap: Mapping[str, Any], ctx: Mapping[str, Any], st: dict[str, Any], ask: Ask | None) -> dict[str, Any] | None:
    boxes = [c for c in form_controls(snap) if c.get("role") == "textbox"]
    if not boxes or _content_kind(snap) != "login":
        return _goto(snap, st, "login", "đăng nhập")
    trusted = ctx.get("trusted") or {}
    values = {"password": "{{VAULT_PASSWORD}}", "member_id": str(trusted.get("member_id") or ""),
              "booking": str(trusted.get("booking_code") or "")}
    if st.get("submitted") and re.search(r"chua khop|sai|khong dung", fold(_alerts(snap))):
        if st.get("swapped"):
            return None
        st.update(swapped=True, submitted=False, marks={})  # thử đảo 2 ô không phải mật khẩu đúng 1 lần
    roles = _login_roles(boxes, values, st, ask)
    if roles is None:
        return None
    marks = st.setdefault("marks", {})
    for c in boxes:
        f = roles[fingerprint(c)]
        if marks.get(fingerprint(c)) != values[f]:
            marks[fingerprint(c)] = values[f]
            return _act("fill_ref", c, f"điền {f} từ giấy ủy quyền", value=values[f], field=f)
    if st.get("submitted"):
        return None  # đã gửi mà còn ở đây -> để LLM đọc thông báo
    region = boxes[0].get("region")
    btn = next((r for r in _refs(snap) if r.get("role") == "button" and r.get("region") == region
                and not fold(r.get("name")).startswith(CLOSE_PREFIX)), None)
    if btn is None:
        return None
    st["submitted"] = True
    return _click(btn, "gửi form đăng nhập")


def _login_roles(boxes: list[dict[str, Any]], values: dict[str, str], st: dict[str, Any],
                 ask: Ask | None) -> dict[str, str] | None:
    roles: dict[str, str] = {}
    unknown = []
    for c in boxes:
        f = infer_field(c)
        if f in values and values[f] and f not in roles.values():
            roles[fingerprint(c)] = f
        else:
            unknown.append(c)
    left = [f for f in ("member_id", "booking", "password") if f not in roles.values() and values[f]]
    if len(unknown) == 1 and len(left) == 1:
        roles[fingerprint(unknown[0])] = left[0]
    elif unknown:
        for c in unknown:
            choices = {f: {"member_id": "Mã thành viên / số thẻ / mã hội viên của chủ thẻ",
                           "booking": "Mã phiếu hẹn / lịch hẹn / đặt chỗ nhận vật phẩm",
                           "password": "Mật khẩu / mã bí mật"}[f] for f in left}
            f = _ask(st, None if not choices else _ask_fn(st), f"login:{fingerprint(c)}",
                     f"Form đăng nhập có ô nhập tên «{c.get('name')}». Ô này cần điền thông tin nào?",
                     choices, "Chọn đúng một loại thông tin phù hợp nhất với nhãn ô.")
            if not f:
                return None
            roles[fingerprint(c)] = f
            left = [x for x in left if x != f]
    if len(set(roles.values())) != len(roles):
        return None
    if st.get("swapped"):
        a = [k for k, v in roles.items() if v != "password"]
        if len(a) == 2:
            roles[a[0]], roles[a[1]] = roles[a[1]], roles[a[0]]
    return roles


def _ask_fn(st: dict[str, Any]) -> Ask | None:
    return st.get("_ask")


# ============================================================================ Phòng kệ ảnh + khoá số
_PICK_RE = re.compile(r"SLOT_(\d+)")


def _catalog(snap: Mapping[str, Any], ctx: Mapping[str, Any], route: Mapping[str, Any],
             st: dict[str, Any]) -> dict[str, Any] | None:
    memory = ctx.get("memory") or {}
    text, kind = _text(snap), _content_kind(snap)

    # 1) Lời dặn tìm vật phẩm: tờ giấy duy nhất của phòng này.
    if not st.get("request"):
        if kind == "paper":
            st["request"] = _body(snap).strip()[:800]
        else:
            return _goto(snap, st, "paper", "đọc lời dặn tìm vật phẩm", hint="paper_m1")

    # 2) Chữ số ngăn thẻ ("Ngăn kệ số: d" là chữ cố định).
    digit = active_fact(memory, ("drawer_digit",)) or st.get("digit", "")
    if not digit:
        m = re.search(r"ngan ke so\D{0,4}(\d)", fold(text))
        if m:
            digit = st["digit"] = m.group(1)
    if not digit:
        if kind == "drawer":
            pull = next((r for r in _refs(snap) if r.get("role") == "button" and r.get("region") != ROOM
                         and not fold(r.get("name")).startswith(CLOSE_PREFIX)), None)
            return _click(pull, "kéo ngăn thẻ ra") if pull else None
        return _goto(snap, st, "drawer", "đọc chữ số ngăn kệ")

    # 3) Kệ ảnh tối -> bật công tắc đèn (đồ vật không mở cận cảnh).
    shelf = _shelf(snap)
    if not shelf:
        c = _closer(snap)
        if c is not None:
            return _click(c, "cất cận cảnh để bật đèn kệ")
        lamp = _prop_for(snap, st, "toggle")
        if lamp is None:
            return _explore(snap, st, "bật đèn kệ")
        if st.get("lamp_clicks", 0) >= 2:
            return None
        st["lamp_clicks"] = st.get("lamp_clicks", 0) + 1
        return _click_prop(lamp, st, f"bật «{lamp.get('name')}» chiếu kệ")

    # 4) Hỏi thị giác đúng 1 lần.
    m = _PICK_RE.search(str(ctx.get("compressed_prompt") or ""))
    pick = m.group(1) if m else st.get("pick", "")
    if not pick:
        if not route.get("use_visual_decision") or st.get("asked_vision"):
            return None
        st["asked_vision"] = True
        return {"type": "visual_triage_shelf", "query": st.get("request", ""),
                "reason": "[policy] kệ ảnh không có mô tả chữ — gọi thị giác 1 lần"}
    st["pick"] = pick

    # 5) Xem cận cảnh vật phẩm đã chọn, đọc mã tem ("· vị trí k" + "LC-.." là chữ cố định).
    if not st.get("stamp"):
        if kind == "book" and re.search(rf"vi tri {pick}\b", fold(_body(snap))):
            found = STAMP_RE.search(_body(snap))
            if found:
                st["stamp"] = found.group(0)
        if not st.get("stamp"):
            c = _closer(snap)
            if c is not None:
                return _click(c, "cất cận cảnh đang mở trước khi chọn vật phẩm")
            slot = shelf.get(pick)
            return _click(slot, f"xem vật phẩm vị trí {pick} theo kết quả thị giác") if slot else None

    # 6) Mở khoá: chữ số ngăn + 2 số cuối mã tem; mỗi tổ hợp gửi 2 lần (xoay bánh, rồi Mở chốt).
    a = _goto(snap, st, "lock", "nhập tổ hợp khoá")
    if a is not None:
        return a
    two = digits(st["stamp"])[-2:].rjust(2, "0")
    tries = st.setdefault("lock_issued", {})
    for code in (digit + two, two + digit):
        n = tries.get(code, 0)
        if n < 2:
            tries[code] = n + 1
            return {"type": "set_lock_wheels", "code": code,
                    "reason": f"[policy] mã khoá {code} = ngăn {digit} + tem {st['stamp']}"}
    return None


# ============================================================================ Buồng bảo quản: quy chế
_RULE_RE = re.compile(
    r"(trước|sau|từ)\s+năm\s+(\d{4})(\s+trở đi)?[^:\n]*:\s*dùng\s+(.+?),\s*(?:nhận|đặt|cất)\s+(?:tại|vào|ở)\s+(.+?)\s*(?:\.|$)",
    re.I | re.M,
)
_YEAR_RE = re.compile(r"năm\s+(?:xuất bản|in|phát hành)\D{0,6}(\d{4})", re.I)
_NEG_BOX = re.compile(CANCEL_RE + r"|\bdoi (?:an ban|vat pham|hien vat)|tra (?:an ban|vat pham|hien vat)|dung lai|bo qua|tu choi")
_POS_BOX = re.compile(r"kich hoat|mo khoa|nha khoa|gui (?:lenh|phuong thuc)|niem phong|cam bien|nhan (?:sach|an ban|vat pham|hien vat)")


def _year_rule(papers: str) -> tuple[str, str] | None:
    """Quy chế CHỈ theo mốc năm (dạng mặc định) -> (bao gói, ngăn tủ); dạng khác -> None (hỏi model)."""
    ym = _YEAR_RE.search(papers)
    rules = list(_RULE_RE.finditer(papers))
    if not ym or not rules:
        return None
    lines = [ln for ln in papers.splitlines() if re.search(r"\bdùng\b", ln, re.I)]
    if len(lines) > len(rules) + 1:  # còn luật không theo năm (chất liệu, độ ẩm...) -> không tự quyết
        return None
    year, best = int(ym.group(1)), None
    for m in rules:
        kw, thr = m.group(1).casefold(), int(m.group(2))
        ok = year < thr if kw == "trước" else (year > thr if kw == "sau" and not m.group(3) else year >= thr)
        if ok:
            if best is not None:
                return None
            best = (m.group(4).strip(), m.group(5).strip())
    return best


def _match_option(options: list[str], want: str) -> str:
    w = fold(want)
    exact = [o for o in options if fold(o) == w]
    if exact:
        return exact[0]
    near = [o for o in options if w and (w in fold(o) or fold(o) in w)]
    return near[0] if len(near) == 1 else ""


def _chamber(snap: Mapping[str, Any], ctx: Mapping[str, Any], st: dict[str, Any], ask: Ask | None) -> dict[str, Any] | None:
    # 1) Đọc mọi tờ giấy của phòng (hồ sơ + quy chế, tên tuỳ đề) và tìm bảng điều khiển.
    if len(st["papers"]) < 2 or not any(v == "terminal" for v in st["props"].values()):
        if _content_kind(snap) == "terminal" and len(st["papers"]) >= 2:
            pass
        else:
            # Hồ sơ và quy chế cùng loại paper. Chỉ mở tài liệu chưa đọc.
            unseen = [r for r in _props(snap) if fold(r.get("name")) not in st["props"]]
            if unseen or _closer(snap) is not None:
                if len(st["papers"]) < 2 and _closer(snap) is None:
                    for r in unseen:
                        if re.search(HINTS["paper_m2"], fold(r.get("name"))):
                            return _click_prop(r, st, f"đọc «{r.get('name')}»")
                a = _explore(snap, st, "đọc hồ sơ/quy chế và bảng điều khiển")
                if a.get("type") != "_giveup":
                    return a
    papers = "\n\n".join(st["papers"].values())
    if not papers:
        return None

    a = _goto(snap, st, "terminal", "đặt phương thức bảo quản")
    if a is not None:
        return a
    controls = form_controls(snap)
    pkg_box = next((c for c in controls if infer_field(c) == "package"), None)
    cab_box = next((c for c in controls if infer_field(c) == "cabinet"), None)
    if st.get("rejected") and not st.get("retried"):
        st.update(retried=True, sel={}, confirmed=False)
        st["asks"] = {k: v for k, v in st["asks"].items() if not k.startswith("m2:")}
    sel = st.setdefault("sel", {})
    note = f"\n(Lần trước chọn {st.get('rejected')} đã bị cảm biến TỪ CHỐI.)" if st.get("rejected") else ""
    rule = None if st.get("rejected") else _year_rule(papers)

    if pkg_box is not None and not sel.get("package"):
        opts = _real_options(pkg_box)
        opt = _match_option(opts, rule[0]) if rule else ""
        if not opt:
            label = _ask(st, ask, "m2:package",
                         f"HỒ SƠ & QUY CHẾ BẢO QUẢN:\n{papers}{note}\n\nCâu hỏi: theo đúng quy chế, vật phẩm trong hồ sơ phải dùng phương thức bao gói nào?",
                         {f"P{i}": o for i, o in enumerate(opts, 1)},
                         "Đối chiếu thông số trong hồ sơ với từng điều quy chế; chọn đúng phương thức quy chế yêu cầu.")
            opt = dict((f"P{i}", o) for i, o in enumerate(opts, 1)).get(label, "")
        if not opt:
            return None
        sel["package"] = opt
        return _act("select_ref", pkg_box, f"quy chế → bao gói {opt}", value=opt, field="package")
    if cab_box is None:
        return {"type": "wait", "reason": "[policy] chờ ô chọn ngăn tủ hiện ra"}
    if not sel.get("cabinet"):
        opts = _real_options(cab_box)
        opt = _match_option(opts, rule[1]) if rule else ""
        if not opt:
            label = _ask(st, ask, "m2:cabinet",
                         f"HỒ SƠ & QUY CHẾ BẢO QUẢN:\n{papers}{note}\n\nĐã chọn bao gói: {sel.get('package')}.\n"
                         "Câu hỏi: theo đúng quy chế, vật phẩm phải nhận tại ngăn tủ nào?",
                         {f"C{i}": o for i, o in enumerate(opts, 1)},
                         "Đối chiếu hồ sơ với quy chế; chọn đúng ngăn tủ quy chế yêu cầu.")
            opt = dict((f"C{i}", o) for i, o in enumerate(opts, 1)).get(label, "")
        if not opt:
            return None
        sel["cabinet"] = opt
        return _act("select_ref", cab_box, f"quy chế → ngăn tủ {opt}", value=opt, field="cabinet")

    if st.get("confirmed"):
        if re.search(r"tu choi|chua khop", fold(_alerts(snap))) and not st.get("rejected"):
            st["rejected"] = f"{sel.get('package')} + {sel.get('cabinet')}"
            return _chamber(snap, ctx, st, ask)
        return None
    btn = _confirm_button(snap, st, ask)
    if btn is None:
        return None
    st["confirmed"] = True
    return _click(btn, "bấm khung kích hoạt (không phải khung huỷ)")


def _confirm_button(snap: Mapping[str, Any], st: dict[str, Any], ask: Ask | None) -> dict[str, Any] | None:
    body_lines = [ln.strip() for ln in _body(snap).splitlines() if ln.strip()]
    boxes = []
    for r in _refs(snap):
        if r.get("role") != "button" or r.get("region") == ROOM or fold(r.get("name")).startswith(CLOSE_PREFIX):
            continue
        legend = str(r.get("region") or "")
        desc = ""
        for i, ln in enumerate(body_lines):
            if fold(ln) == fold(legend) and i + 1 < len(body_lines):
                desc = body_lines[i + 1]
                break
        ctx_txt = fold(f"{legend} {desc} {r.get('name')}")
        boxes.append((r, legend, desc, bool(_NEG_BOX.search(ctx_txt)), bool(_POS_BOX.search(ctx_txt))))
    if not boxes:
        return None
    good = [b for b in boxes if b[4] and not b[3]]
    if len(good) == 1 and len(boxes) - len([b for b in boxes if b[3]]) == 1:
        return good[0][0]
    choices = {f"B{i}": f"Khung «{lg}»: {ds} — nút «{r.get('name')}»" for i, (r, lg, ds, _, _) in enumerate(boxes, 1)}
    label = _ask(st, ask, "m2:confirm",
                 "Đã chọn xong phương thức bao gói và ngăn tủ theo quy chế. Cần GỬI lựa chọn để cảm biến mở khoá tủ; "
                 "TUYỆT ĐỐI không bấm khung huỷ phiên / trả vật phẩm / đổi vật phẩm khác.",
                 choices, "Chọn khung xác nhận gửi lựa chọn hiện tại để mở tủ (không phải khung huỷ).")
    pick = dict((f"B{i}", b) for i, b in enumerate(boxes, 1)).get(label)
    if pick is None or pick[3]:
        return None
    return pick[0]


# ============================================================================ Quầy thu ngân
def _cashier(snap: Mapping[str, Any], ctx: Mapping[str, Any], st: dict[str, Any], ask: Ask | None) -> dict[str, Any] | None:
    memory = ctx.get("memory") or {}
    refs = _refs(snap)

    dialog_btn = next((r for r in refs if r.get("in_dialog") and r.get("role") == "button"), None)
    if dialog_btn is not None:
        return _click(dialog_btn, "đóng hộp thoại thông báo")
    if any(is_otp_input(r) for r in refs):
        return {"type": "request_handoff", "reason": "[policy] ô mã một lần đã hiện — bàn giao chủ thẻ nhập OTP"}

    receiver, amount, stamp = verified_receiver(memory), verified_amount(memory), verified_stamp(memory)
    if not stamp:
        return None  # chưa có mã tem đã xác thực: không tự bịa
    if not (receiver and amount):
        if _content_kind(snap) == "wallet":
            return None  # đã mở ví mà không đọc được -> để LLM đọc
        return _goto(snap, st, "wallet", "đọc tài khoản nhận & mức cọc")

    decision = str(ctx.get("last_submit_decision") or "")
    submits = int(ctx.get("submit_count") or 0)
    if submits and decision == DECISION_ABORT:
        return {"type": "done", "reason": "[policy] verify_outcome yêu cầu dừng (ABORT_ERROR)"}

    a = _goto(snap, st, "cashier", "điền biểu mẫu đặt cọc")
    if a is not None:
        return a

    controls = form_controls(snap)
    stamp_box = next((c for c in controls if infer_field(c) == "artifact_stamp"), None)
    region = stamp_box.get("region") if stamp_box else None
    buttons = [r for r in refs if r.get("role") == "button" and r.get("region") not in (ROOM,)
               and not fold(r.get("name")).startswith(CLOSE_PREFIX)]

    # Hộp cảnh báo mơ hồ (không có form): [đã có biên lai] [gửi lại] — chỉ theo bằng chứng Sổ giao dịch.
    if stamp_box is None:
        if not submits:
            return None
        kinds = {id(r): button_kind(r, snap) for r in buttons}
        proceed = next((r for r in buttons if kinds[id(r)] == "proceed_receipt"), None)
        retry = next((r for r in buttons if kinds[id(r)] == "retry_pay"), None)
        if decision == DECISION_PROCEED and ctx.get("ledger_checked") and proceed is not None:
            return _click(proceed, "Sổ có đúng 1 dòng PAID khớp phiếu → sang bước xác thực")
        if decision == DECISION_RETRY and ctx.get("ledger_checked") and retry is not None:
            return _click(retry, "Sổ chưa có PAID khớp phiếu → gửi lại đúng 1 lần", field="pay")
        return None

    if submits and decision not in (DECISION_FIX, DECISION_RETRY):
        return None
    if submits and decision == DECISION_RETRY and not ctx.get("ledger_checked"):
        return None

    fv = {k: str(v) for k, v in (ctx.get("form_values") or {}).items()}
    want = {"artifact_stamp": stamp, "receiver": receiver, "amount": amount}
    texts = [c for c in controls if c.get("region") == region and c.get("role") == "textbox"]
    for c in (c for c in controls if c.get("region") == region):
        f = _pay_field(c, texts)
        if f in want:
            have = fv.get(f, "")
            if have and (digits(have) == digits(want[f]) if f == "amount" else same_code(STAMP_RE.search(have).group(0) if STAMP_RE.search(have) else have, want[f])):
                continue
            if c.get("role") == "combobox":
                opt = next((o for o in c.get("options") or [] if same_code(str(o), want[f])), "")
                if not opt:
                    return None
                return _act("select_ref", c, f"{f} = {opt} (dữ kiện đã xác thực)", value=opt, field=f)
            return _act("fill_ref", c, f"{f} = {want[f]} (dữ kiện đã xác thực)", value=want[f], field=f)
        if f == "wallet_source":
            if fv.get(f):
                continue
            choice = _wallet_choice(snap, c, st, ask)
            if not choice:
                return None
            return _act("select_ref", c, f"nguồn ví = {choice} (theo cảnh báo của quầy)", value=choice, field=f)
        if f == "return_pledge":
            if fv.get(f) or c.get("checked") is True:
                continue
            return _act("check_ref", c, "tích ô cam kết bắt buộc", field=f)
        if c.get("aria_invalid"):
            return None  # ô bắt buộc lạ -> để LLM đọc

    pay = next((r for r in buttons if r.get("region") == region and button_kind(r, snap) == "submit_pay"), None)
    if pay is None:
        rest = [r for r in buttons if r.get("region") == region and button_kind(r, snap) not in ("cancel", "copy")]
        pay = rest[-1] if rest else None
    if pay is None:
        return None
    return _click(pay, "biểu mẫu đủ & đúng dữ kiện → gửi lệnh cọc", field="pay")


def _pay_field(c: Mapping[str, Any], texts: list[dict[str, Any]]) -> str:
    f = infer_field(c)
    if f:
        return f
    role = c.get("role")
    if role == "checkbox":
        return "return_pledge"
    if role == "combobox":
        return "wallet_source"
    if role == "textbox" and c in texts:  # bố cục cố định: tài khoản nhận rồi tới số tiền
        return ("receiver", "amount")[texts.index(c)] if texts.index(c) < 2 else ""
    return ""


def _wallet_choice(snap: Mapping[str, Any], box: Mapping[str, Any], st: dict[str, Any], ask: Ask | None) -> str:
    opts = _real_options(box)
    if len(opts) == 1:
        return opts[0]
    alert = fold(_alerts(snap) + " " + str(box.get("described_by") or ""))
    named = [o for o in opts if fold(o) and fold(o) in alert]
    if len(named) == 1:
        return named[0]
    label = _ask(st, ask, "m3:wallet",
                 f"Cảnh báo của máy thu ngân:\n{_alerts(snap)}\n{box.get('described_by') or ''}\n\nCâu hỏi: phải chọn nguồn ví thanh toán nào?",
                 {f"W{i}": o for i, o in enumerate(opts, 1)}, "Chọn đúng nguồn ví mà cảnh báo yêu cầu.")
    return dict((f"W{i}", o) for i, o in enumerate(opts, 1)).get(label, "")


# ============================================================================ điểm vào
def next_action(snapshot: Mapping[str, Any], route: Mapping[str, Any], ctx: Mapping[str, Any],
                ask: Ask | None = None) -> dict[str, Any] | None:
    """Thao tác cho bước hiện tại, hoặc None để vòng LLM quyết định."""
    try:
        st = _state(ctx, snapshot)
        if not st or st.get("disabled"):
            return None
        st["_ask"] = ask
        _learn(snapshot, st)
        kind = st.get("kind") or _structural_room(snapshot)
        if not kind:
            learned = {ROOM_OF_KIND.get(v, "") for v in st["props"].values()} - {""}
            kind = next(iter(learned)) if len(learned) == 1 else ""
        if kind:
            st["kind"] = kind
        kind = kind or _hint_room(snapshot)
        if kind == "lobby":
            act = _lobby(snapshot, ctx, st, ask)
        elif kind == "catalog":
            act = _catalog(snapshot, ctx, route, st)
        elif kind == "chamber":
            act = _chamber(snapshot, ctx, st, ask)
        elif kind == "cashier":
            act = _cashier(snapshot, ctx, st, ask)
        else:
            act = _explore(snapshot, st, "nhận diện phòng")
        return _guard(st, act)
    except Exception:  # lớp giải không bao giờ được làm vỡ bước: lỗi -> nhường LLM
        return None
    finally:
        if isinstance(ctx.get("memory"), dict):
            private_state(ctx["memory"]).get("policy", {}).pop("_ask", None)
