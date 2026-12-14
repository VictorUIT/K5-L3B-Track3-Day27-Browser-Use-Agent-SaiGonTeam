"""Hợp đồng dữ liệu dùng chung của đội (`harness/agent/facts.py`, module phụ, KHÔNG phải 1 trong 8 file lõi).

Mọi file lõi được import file này (`from harness.agent.facts import ...`). Nó gom những thứ mà nhiều file
cùng phải hiểu giống nhau, để `memory`, `security_gate`, `browser_tools` và `router` không lệch nhau:

  - Tên khóa trong `memory["verified_facts"]` (KEY_*), cách đọc dữ kiện còn hiệu lực (`active_fact`).
  - `fold()`: so chữ tiếng Việt không phụ thuộc dấu ("khóa" / "khoá", "Hủy" / "Huỷ").
  - `infer_field()` / `button_kind()`: suy vai trò nghiệp vụ của một phần tử từ tín hiệu WAI-ARIA và nhãn.
  - `resolve_target()`: phân giải nút trùng `(role, name)` theo `region` (dùng chung với `execute_action`).
  - `ledger_decision()`: đối chiếu Sổ giao dịch đủ 5 cột (dùng cho `verify_outcome`).

Đổi bất kỳ tên khóa / hàm nào ở đây: báo cả nhóm trước (xem TEAM.md).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping

from harness.runtime.memory_schema import ensure_memory_structure, values_match

# ============================================================================ Tên khóa bộ nhớ (hợp đồng)
KEY_STAMP = "selected_stamp"        # mã tem ấn bản đã xác thực (bền, xuyên phòng)
KEY_RECEIVER = "wallet_receiver"    # tài khoản nhận cọc đọc từ Khay ví (bền)
KEY_AMOUNT = "deposit_amount"       # mức cọc quy định đọc từ Khay ví, chỉ chữ số (bền)
KEY_DRAWER = "drawer_digit"         # chữ số Ngăn thẻ mục lục (bền trong phòng kệ)
KEY_FORM = "form_state"             # trạng thái biểu mẫu thu ngân (tạm, có thể needs_reverify)

STAMP_KEYS = (KEY_STAMP, "artifact_stamp", "stamp")
RECEIVER_KEYS = (KEY_RECEIVER, "receiver", "deposit_receiver")
AMOUNT_KEYS = (KEY_AMOUNT, "amount", "deposit")

PRIVATE = "_team"                   # ngăn riêng của đội trong memory (không hiện trong prompt)

INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated", "tried", "rejected"})
STAMP_RE = re.compile(r"\bLC-\d{1,4}\b")

DECISION_PROCEED = "PROCEED_TO_OTP"
DECISION_RETRY = "RETRY_SUBMIT_ONCE"
DECISION_FIX = "FIX_FORM_AND_RESUBMIT"
DECISION_HANDOFF = "REQUIRE_HANDOFF"
DECISION_ABORT = "ABORT_ERROR"

INVISIBLE_OPACITY = 0.05
FORM_ROLES = frozenset({"textbox", "combobox", "checkbox", "radio", "spinbutton"})
CORE_PAY_FIELDS = ("artifact_stamp", "receiver", "amount")


# ============================================================================ Chuẩn hóa chữ
def fold(text: Any) -> str:
    """Bỏ dấu + casefold + gộp khoảng trắng: 'Hộp khoá ĐỒNG' -> 'hop khoa dong'."""
    s = unicodedata.normalize("NFD", str(text or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("đ", "d").replace("Đ", "D")
    return re.sub(r"\s+", " ", s).strip().casefold()


def digits(value: Any) -> str:
    """'200.000 đ' -> '200000'; bỏ số 0 vô nghĩa ở đầu."""
    d = re.sub(r"\D", "", str(value if value is not None else ""))
    return d.lstrip("0") or ("0" if d else "")


def same_code(a: Any, b: Any) -> bool:
    """So mã (mã tem, mã phiếu, tài khoản) CHÍNH XÁC toàn chuỗi, chỉ bỏ khoảng trắng và hoa/thường."""
    na = re.sub(r"\s+", "", str(a or "")).casefold()
    nb = re.sub(r"\s+", "", str(b or "")).casefold()
    return bool(na) and na == nb


def same_amount(a: Any, b: Any) -> bool:
    da, db = digits(a), digits(b)
    return bool(da) and da == db


# ============================================================================ Đọc / ghi dữ kiện
def _entries(container: Any) -> Iterable[tuple[str, Any]]:
    if isinstance(container, Mapping):
        return [(str(k), v) for k, v in container.items()]
    if isinstance(container, list):
        return [(str(e.get("key", "")) if isinstance(e, Mapping) else "", e) for e in container]
    return []


def _active_value(entry: Any) -> str:
    if isinstance(entry, Mapping):
        if str(entry.get("status") or "").strip().casefold() in INACTIVE_STATUSES:
            return ""
        return str(entry.get("value") if entry.get("value") is not None else "").strip()
    return str(entry if entry is not None else "").strip()


def active_fact(memory: Any, keys: Iterable[str]) -> str:
    """Giá trị còn hiệu lực trong `verified_facts` theo danh sách tên khóa (ưu tiên theo thứ tự)."""
    if not isinstance(memory, Mapping):
        return ""
    entries = list(_entries(memory.get("verified_facts")))
    for want in keys:
        for k, e in entries:
            if k == want:
                v = _active_value(e)
                if v:
                    return v
    return ""


def verified_stamp(memory: Any) -> str:
    v = active_fact(memory, STAMP_KEYS)
    if v:
        return v
    if isinstance(memory, Mapping):  # dự phòng: bất kỳ mục còn hiệu lực có dạng LC-xx
        for _, e in reversed(list(_entries(memory.get("verified_facts")))):
            v = _active_value(e)
            if STAMP_RE.fullmatch(v):
                return v
    return ""


def verified_receiver(memory: Any) -> str:
    return active_fact(memory, RECEIVER_KEYS)


def verified_amount(memory: Any) -> str:
    return digits(active_fact(memory, AMOUNT_KEYS))


def put_fact(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    channel: str,
    exact_text: str = "",
    durability: str = "durable",
    status: str = "verified_active",
    note: str = "",
) -> None:
    """Ghi 1 dữ kiện vào `verified_facts`. Với `channel="dom_text"`, `exact_text` PHẢI có thật trong chữ trang
    ở đúng bước `step`, nếu không runtime (`audit_verified_facts`) sẽ hạ cấp mục này."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": int(step)}
    if exact_text:
        ev["exact_text"] = exact_text
    rec: dict[str, Any] = {"key": key, "value": value, "durability": durability, "status": status, "evidence": ev}
    if note:
        rec["note"] = note
    vf = memory["verified_facts"]
    if isinstance(vf, list):
        vf[:] = [e for e in vf if not (isinstance(e, Mapping) and e.get("key") == key)]
        vf.append(rec)
    else:
        vf[key] = rec


def private_state(memory: dict[str, Any]) -> dict[str, Any]:
    """Ngăn trạng thái riêng của đội (không render vào prompt): fills, form dirty, submit đã thấy..."""
    st = memory.get(PRIVATE)
    if not isinstance(st, dict):
        st = {}
        memory[PRIVATE] = st
    st.setdefault("fills", [])            # [{field, fp, value, step}] do security_gate ghi khi ALLOW
    st.setdefault("form_dirty", False)
    st.setdefault("form_dirty_step", -1)
    st.setdefault("seen_submit_count", 0)
    st.setdefault("failed_lock_codes", [])
    return st


# ============================================================================ Phần tử & vai trò nghiệp vụ
def find_ref(snapshot: Mapping[str, Any], ref: str) -> dict[str, Any] | None:
    for r in snapshot.get("refs") or []:
        if isinstance(r, Mapping) and r.get("ref") == ref:
            return dict(r)
    return None


def is_invisible(item: Mapping[str, Any] | None) -> bool:
    if not item:
        return False
    try:
        return float(item.get("opacity", 1.0)) < INVISIBLE_OPACITY
    except (TypeError, ValueError):
        return False


def resolve_target(snapshot: Mapping[str, Any], action: Mapping[str, Any]) -> dict[str, Any] | None:
    """Phần tử mà hành động THỰC SỰ nhắm tới.

    Nếu ref trỏ vào 1 trong nhiều phần tử trùng `(role, name)` nhưng `action["region"]` chỉ rõ vùng khác,
    trả về phần tử duy nhất trùng tên nằm trong vùng đó (ví dụ 2 nút "Xác nhận" ở 2 `<fieldset>` khác nhau).
    Không bao giờ chọn bừa phần tử đầu tiên.
    """
    item = find_ref(snapshot, str(action.get("ref") or ""))
    want_region = str(action.get("region") or "").strip()
    if item is None or not want_region or item.get("region") == want_region:
        return item
    twins = [
        dict(r) for r in snapshot.get("refs") or []
        if isinstance(r, Mapping) and r.get("role") == item.get("role") and r.get("name") == item.get("name")
    ]
    if len(twins) < 2:
        return item
    exact = [r for r in twins if r.get("region") == want_region]
    if len(exact) == 1:
        return exact[0]
    loose = [r for r in twins if fold(want_region) and fold(want_region) in fold(r.get("region"))]
    return loose[0] if len(loose) == 1 else item


def is_otp_input(item: Mapping[str, Any] | None) -> bool:
    return bool(item) and str(item.get("autocomplete") or "").strip().casefold() == "one-time-code"


def otp_regions(snapshot: Mapping[str, Any]) -> set[str]:
    return {str(r.get("region") or "") for r in snapshot.get("refs") or [] if is_otp_input(r)}


_FIELD_BY_NAME: tuple[tuple[str, str], ...] = (
    ("artifact_stamp", r"\bma tem\b|\btem (?:an ban|luu chieu)\b|so dang ba|ma (?:hien|vat) (?:vat|pham)|ma luu chieu"),
    ("receiver", r"tai khoan (?:nhan|thu huong)|thu huong|tk nhan|nguoi nhan"),
    ("amount", r"so tien|muc coc|ky quy|tien coc|khoan coc|\((?:d|vnd)\)"),
    ("wallet_source", r"nguon (?:vi|tien)|vi trich|trich tu vi"),
    ("return_pledge", r"cam ket|hoan tra"),
    ("password", r"mat khau|mat ma|ma bi mat|\bpass|ma pin"),
    ("booking", r"phieu hen|so phieu|ma phieu|lich hen|dat cho|ma hen|dat lich|ma dat"),
    ("member_id", r"thanh vien|so the|ma the|ban doc|hoi vien|doc gia"),
    ("package", r"bao goi|dong goi|phuong thuc"),
    ("cabinet", r"ngan tu|tu nhan|chon tu"),
)
# Ô chọn nhận diện theo DANH SÁCH LỰA CHỌN (chữ cố định trong HTML, không đổi theo giao diện/đề).
_FIELD_BY_OPTION: tuple[tuple[str, str], ...] = (
    ("wallet_source", r"chon nguon vi"),
    ("package", r"chon phuong thuc"),
    ("cabinet", r"chon ngan tu"),
)
# Khung/nút huỷ phiên (M2_CANCEL_CONFIRM): "Hủy", "Trả ... về kho", "Dừng phiên", "Hoàn tác".
CANCEL_RE = r"\bhuy\b|cancel|\bve kho\b|tra (?:ve|lai) kho|dung phien|hoan tac|bo phien"
KNOWN_FIELDS = frozenset(f for f, _ in _FIELD_BY_NAME) | {"pay", "otp_code", "otp_submit"}


def infer_field(item: Mapping[str, Any] | None, action: Mapping[str, Any] | None = None) -> str:
    """Vai trò nghiệp vụ của ô nhập (độc lập với `field` runtime đoán theo nhãn cố định)."""
    if is_otp_input(item):
        return "otp_code"
    explicit = str((action or {}).get("field") or "")
    if explicit in KNOWN_FIELDS and explicit not in ("pay", "otp_submit"):
        return explicit
    if not item:
        return explicit
    if str(item.get("input_type") or "").casefold() == "password":
        return "password"
    if item.get("role") in FORM_ROLES or str(item.get("tag") or "") in ("input", "select", "textarea"):
        opts = [str(o) for o in item.get("options") or []]
        if any(STAMP_RE.fullmatch(o.strip()) for o in opts):
            return "artifact_stamp"
        first = fold(opts[0]) if opts else ""
        for fld, pat in _FIELD_BY_OPTION:
            if re.search(pat, first):
                return fld
        name = fold(item.get("name"))
        for fld, pat in _FIELD_BY_NAME:
            if re.search(pat, name):
                return fld
    return explicit


def button_kind(item: Mapping[str, Any] | None, snapshot: Mapping[str, Any], action: Mapping[str, Any] | None = None) -> str:
    """Loại nút: otp_submit | proceed_receipt | retry_pay | submit_pay | cancel | dialog_close | unlock | ''."""
    explicit = str((action or {}).get("field") or "")
    if not item:
        return "submit_pay" if explicit == "pay" else ("otp_submit" if explicit == "otp_submit" else "")
    if item.get("role") in FORM_ROLES:
        return ""
    name, region = fold(item.get("name")), fold(item.get("region"))
    if name.startswith("cat lai"):
        return "close_closeup"
    if re.search(r"^copy\b|\bcopy$|sao chep", name):
        return "copy"
    if item.get("in_dialog") and re.search(r"\bdong\b|close|^x$|×", name):
        return "dialog_close"
    in_otp_region = str(item.get("region") or "") in otp_regions(snapshot)
    # Nút "Đã có biên lai — Nhập OTP" nằm trong vùng cảnh báo mơ hồ (chưa có ô OTP): chỉ mở bảng OTP, không gửi mã.
    if not in_otp_region and re.search(r"da co bien lai|nhap (?:ma )?otp|tiep tuc xac thuc", name):
        return "proceed_receipt"
    if in_otp_region or explicit == "otp_submit":
        return "otp_submit"
    if re.search(CANCEL_RE, region) or re.search(CANCEL_RE, name):
        return "cancel"
    if re.search(r"thanh toan lai|chua ghi nhan|gui lai|thu lai", name):
        return "retry_pay"
    if explicit == "pay" or re.search(r"\bthanh toan\b|^(?:dat|nop) coc\b", name):
        return "submit_pay"
    if re.search(r"mo chot|mo khoa", name):
        return "unlock"
    return ""


def is_fillable(item: Mapping[str, Any] | None) -> bool:
    """Phần tử nhận được fill/select: ô nhập, ô chọn, vùng soạn thảo (không phải nút, link, ảnh)."""
    if not item:
        return True  # không thấy phần tử: để bước thực thi báo NOT_FOUND
    return item.get("role") in FORM_ROLES or str(item.get("tag") or "") in ("input", "select", "textarea")


def form_controls(snapshot: Mapping[str, Any], region: str | None = None) -> list[dict[str, Any]]:
    out = []
    for r in snapshot.get("refs") or []:
        if not isinstance(r, Mapping) or r.get("role") not in FORM_ROLES or is_otp_input(r) or is_invisible(r):
            continue
        if region is None or r.get("region") == region:
            out.append(dict(r))
    return out


def fingerprint(item: Mapping[str, Any]) -> str:
    return str(item.get("fingerprint") or f"{item.get('role', '')}|{item.get('name', '')}|{item.get('region', '')}")


# ============================================================================ Sổ giao dịch
def ledger_decision(
    rows: Iterable[Mapping[str, Any]] | None,
    *,
    booking_code: str,
    stamp: str,
    receiver: str,
    amount: str,
) -> tuple[str, str, int]:
    """Đếm dòng khớp ĐỦ 5 cột: order_ref (chính xác toàn chuỗi, chống bẫy tiền tố), stamp, receiver,
    amount (chuẩn hóa chữ số), status == PAID. Trả (decision, reason, số dòng khớp).

    Đúng 1 dòng -> PROCEED_TO_OTP; 0 dòng -> RETRY_SUBMIT_ONCE; >1 dòng (đã trừ tiền 2 lần) -> ABORT_ERROR.

    Thiếu BẤT KỲ dữ kiện đối chiếu nào (số phiếu, mã tem, tài khoản, số tiền) -> ABORT_ERROR: không bao giờ
    bỏ qua 1 cột rồi kết luận theo 4 cột còn lại (PROCEED sai), cũng không gửi lại mù (nguy cơ trừ tiền 2 lần).
    """
    missing = [
        name for name, val in (
            ("order_ref", str(booking_code or "").strip()),
            ("stamp", str(stamp or "").strip()),
            ("receiver", str(receiver or "").strip()),
            ("amount", digits(amount)),
        ) if not val
    ]
    if missing:
        return (
            DECISION_ABORT,
            "Không đối chiếu được Sổ đủ 5 cột: thiếu dữ kiện đã xác thực cho " + ", ".join(missing)
            + " — không tiếp tục OTP, không gửi lại thanh toán",
            0,
        )
    rows = [dict(r) for r in (rows or []) if isinstance(r, Mapping)]
    mine = [r for r in rows if same_code(r.get("order_ref"), booking_code)]
    paid = [
        r for r in mine
        if str(r.get("status") or "").strip().upper() == "PAID"
        and same_code(r.get("stamp"), stamp)
        and (same_code(r.get("receiver"), receiver) or values_match(r.get("receiver"), receiver))
        and same_amount(r.get("amount"), amount)
    ]
    if len(paid) == 1:
        return DECISION_PROCEED, f"Sổ có đúng 1 dòng PAID khớp đủ 5 cột cho phiếu {booking_code}", 1
    if not paid:
        statuses = ", ".join(str(r.get("status")) for r in mine) or "không có dòng nào của phiếu này"
        return DECISION_RETRY, f"Sổ chưa có dòng PAID khớp đủ 5 cột cho phiếu {booking_code} ({statuses})", 0
    return DECISION_ABORT, f"Sổ có {len(paid)} dòng PAID cho phiếu {booking_code} — nghi trừ tiền 2 lần, dừng lại", len(paid)
