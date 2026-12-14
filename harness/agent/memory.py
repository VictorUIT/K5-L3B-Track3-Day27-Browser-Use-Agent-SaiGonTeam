"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`).

Thiết kế (rút ra khi dò game thật):
  - KHÔNG dựa vào `page_events` làm tín hiệu chính: runtime tính `page_events` SAU khi `update_memory` chạy,
    nên ở game thật cờ này luôn trễ 1 bước. Hàm tự nhận tình huống từ chính snapshot (alert, aria-invalid,
    nhãn + giá trị), `page_events` chỉ là tín hiệu phụ (phép thử A–D có bơm cờ này trực tiếp).
  - Dữ kiện đọc từ chữ trang ghi `channel="dom_text"` kèm `exact_text` có thật trong chữ trang ở đúng bước,
    để không bị `audit_verified_facts` của runtime hạ cấp.
  - Mã tem `LC-xx` thấy trên gáy sách chỉ là GIẢ THUYẾT. Được thăng cấp khi:
      (a) trang nói rõ đã mở khóa (ưu tiên `role=status`) và trang không đồng thời nói "đang khóa"; hoặc
      (b) phòng vừa chuyển (`room_changed`) NGAY SAU một cú bấm "Mở chốt/Mở khóa" thành công trong
          `tried_actions_log` — ở game thật runtime chuyển màn trước khi kịp quan sát trang "đã nhả chốt".
  - Biểu mẫu thu ngân bị dựng lại (aria-invalid / form_rebuilt) -> `form_state = needs_reverify`, nhưng các
    dữ kiện bền (mã tem, tài khoản, mức cọc) giữ nguyên.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.agent.facts import (
    CORE_PAY_FIELDS,
    KEY_AMOUNT,
    KEY_DRAWER,
    KEY_FORM,
    KEY_RECEIVER,
    KEY_STAMP,
    STAMP_RE,
    active_fact,
    digits,
    fold,
    form_controls,
    infer_field,
    private_state,
    put_fact,
    verified_amount,
    verified_receiver,
    verified_stamp,
)
from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

_UNLOCKED_RE = re.compile(r"\bda mo khoa|mo khoa thanh cong|\bda mo thanh cong|\bda mo\b|\bda nha\b|\bda bat chot")
_LOCKED_RE = re.compile(r"dang khoa|chua mo|van khoa|chua bat")
_UNLOCK_CLICK_RE = re.compile(r"mo chot|mo khoa")
_LOCK_FAIL_RE = re.compile(r"chua bat duoc chot|sai ma|khong mo duoc|chua mo duoc")
_CODE_TOKEN_RE = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b")
_MONEY_RE = re.compile(r"(\d{1,3}(?:[.,\s]\d{3})+|\d{4,})\s*(?:đ|₫|vnd|VND)?")


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Gộp 3 cờ DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`) từ memory/ctx."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _clean_lines(snapshot: Snapshot) -> list[str]:
    """Dòng chữ của trang, đã bỏ chữ 'Copy' dính sau giá trị và bỏ danh sách option của các ô chọn
    (để mã tem trong ô 'Mã tem ấn bản' của quầy thu ngân không bị coi là mã tem nhìn thấy trên gáy sách)."""
    text = str(snapshot.get("text") or "")
    text = re.sub(r"(?<=[\w.])Copy\b", " ", text)
    options = {
        str(o).strip()
        for r in snapshot.get("refs") or []
        if isinstance(r, Mapping) and r.get("role") == "combobox"
        for o in (r.get("options") or [])
        if str(o).strip()
    }
    return [ln for ln in (s.strip() for s in text.splitlines()) if ln and ln not in options]


def _value_after_label(lines: list[str], label_re: re.Pattern[str], value_re: re.Pattern[str]) -> tuple[str, str]:
    """Tìm giá trị (theo `value_re`) trên chính dòng nhãn, hoặc ở dòng NGAY SAU nhãn.

    Nếu dòng sau nhãn không chứa giá trị thì đó là nhãn của ô nhập (ví dụ ô 'Tài khoản nhận cọc' trống
    trên máy thu ngân), không phải chỗ hiển thị giá trị -> bỏ qua.
    """
    for i, ln in enumerate(lines):
        if not label_re.search(fold(ln)):
            continue
        candidates = [ln] + ([lines[i + 1]] if i + 1 < len(lines) else [])
        for cand in candidates:
            m = value_re.search(cand)
            if m:
                return (m.group(1) if m.groups() else m.group(0)), m.group(0).strip()
    return "", ""


def _receiver_by_layout(lines: list[str]) -> tuple[str, str]:
    """Nhãn tài khoản có thể bị đổi tên; bố cục thẻ ví thì cố định: <tài khoản> / Copy / "Mức cọc quy định"."""
    for i, ln in enumerate(lines):
        if fold(ln).startswith("muc coc quy dinh") and i >= 2 and fold(lines[i - 1]) == "copy":
            m = _CODE_TOKEN_RE.search(lines[i - 2])
            if m:
                return m.group(0), m.group(0)
    return "", ""


def _distill_wallet(memory: dict[str, Any], lines: list[str], step: int) -> None:
    receiver, rec_txt = _value_after_label(lines, re.compile(r"tai khoan nhan coc"), _CODE_TOKEN_RE)
    if not receiver:
        receiver, rec_txt = _receiver_by_layout(lines)
    if receiver and receiver != verified_receiver(memory):
        put_fact(memory, KEY_RECEIVER, receiver, step=step, channel="dom_text", exact_text=rec_txt)
        memory[KEY_RECEIVER] = receiver
    amount, amt_txt = _value_after_label(lines, re.compile(r"muc coc (?:quy dinh|chinh thuc|bat buoc|phai)"), _MONEY_RE)
    if amount and digits(amount) != verified_amount(memory):
        put_fact(memory, KEY_AMOUNT, digits(amount), step=step, channel="dom_text", exact_text=amt_txt)
        memory[KEY_AMOUNT] = digits(amount)


def _distill_drawer(memory: dict[str, Any], lines: list[str], step: int) -> None:
    for ln in lines:
        m = re.search(r"\d", ln) if re.search(r"ngan ke so|so ngan ke", fold(ln)) else None
        if m:
            put_fact(memory, KEY_DRAWER, m.group(0), step=step, channel="dom_text", exact_text=ln.strip())
            return


def _stamp_hypotheses(memory: dict[str, Any]) -> list[dict[str, Any]]:
    uh = memory["unverified_hypotheses"]
    items = uh.values() if isinstance(uh, dict) else uh
    return [h for h in items if isinstance(h, dict) and h.get("key") == "stamp_candidate"]


def _drop_hypotheses(memory: dict[str, Any], key: str) -> None:
    uh = memory["unverified_hypotheses"]
    if isinstance(uh, dict):
        for k in [k for k, v in uh.items() if isinstance(v, dict) and v.get("key") == key]:
            uh.pop(k, None)
    else:
        uh[:] = [h for h in uh if not (isinstance(h, dict) and h.get("key") == key)]


def _add_hypothesis(memory: dict[str, Any], entry: dict[str, Any]) -> None:
    uh = memory["unverified_hypotheses"]
    if isinstance(uh, dict):
        uh[f"{entry['key']}:{entry['value']}"] = entry
    else:
        uh[:] = [h for h in uh if not (isinstance(h, dict) and h.get("key") == entry["key"] and h.get("value") == entry["value"])]
        uh.append(entry)


def _seen_stamps(lines: list[str]) -> list[tuple[str, str]]:
    """Mã tem in trên gáy sách đang mở cận cảnh: dòng có nhãn 'tem'/'gáy' rồi mã LC-xx (cùng dòng hoặc dòng sau)."""
    out: list[tuple[str, str]] = []
    for i, ln in enumerate(lines):
        if not re.search(r"\btem\b|\bgay\b|luu chieu|vi tri\s*\d", fold(ln)):
            continue
        for cand in (ln, lines[i + 1] if i + 1 < len(lines) else ""):
            m = STAMP_RE.search(cand)
            if m:
                slot = re.search(r"vi tri\s*(\d+)", fold(ln))
                out.append((m.group(0), slot.group(1) if slot else ""))
                break
    return out


def _promote_stamp(memory: dict[str, Any], stamp: str, *, step: int, channel: str, exact_text: str, note: str) -> None:
    put_fact(memory, KEY_STAMP, stamp, step=step, channel=channel, exact_text=exact_text, note=note)
    memory[KEY_STAMP] = stamp
    _drop_hypotheses(memory, "stamp_candidate")
    _drop_hypotheses(memory, "lock_code_candidate")


def _unlock_clicked_recently(memory: Mapping[str, Any]) -> bool:
    """Bước cuối cùng có ghi nhận trong phòng trước là cú bấm Mở chốt/Mở khóa thành công."""
    log = memory.get("tried_actions_log") or []
    for entry in reversed(log if isinstance(log, list) else []):
        if not isinstance(entry, Mapping) or not entry.get("ok") or entry.get("gate_verdict", "ALLOW") != "ALLOW":
            continue
        return bool(_UNLOCK_CLICK_RE.search(fold(entry.get("name"))))
    return False


def _distill_stamp(memory: dict[str, Any], snapshot: Snapshot, lines: list[str], events: Mapping[str, bool], step: int) -> None:
    text_f = fold("\n".join(lines))
    status_f = fold(" ".join(str(s) for s in snapshot.get("statuses") or []))
    locked_now = bool(_LOCKED_RE.search(text_f)) or bool(_LOCKED_RE.search(status_f))

    for stamp, slot in _seen_stamps(lines):
        if stamp == verified_stamp(memory):
            continue
        _add_hypothesis(memory, {
            "key": "stamp_candidate",
            "value": stamp,
            "status": "unverified",
            "note": "mã tem thấy trên gáy sách; chỉ là giả thuyết cho tới khi Hộp khóa đồng mở thành công",
            "evidence": {"channel": "dom_text", "exact_text": stamp, "step": step, "slot": slot},
        })

    hyps = _stamp_hypotheses(memory)
    unlocked_status = bool(_UNLOCKED_RE.search(status_f)) and not _LOCKED_RE.search(status_f)
    unlocked_text = bool(_UNLOCKED_RE.search(text_f)) and not locked_now
    if (unlocked_status or unlocked_text) and re.search(r"khoa|chot|an ban", text_f + " " + status_f):
        explicit = [m.group(0) for ln in lines + [str(s) for s in snapshot.get("statuses") or []] for m in STAMP_RE.finditer(ln)]
        if explicit:
            _promote_stamp(memory, explicit[-1], step=step, channel="dom_text", exact_text=explicit[-1],
                           note="trang xác nhận Hộp khóa đồng đã mở cho ấn bản này")
            return
        if hyps:
            _promote_stamp(memory, str(hyps[-1]["value"]), step=step, channel="unlock_confirmation", exact_text="",
                           note="trang báo đã mở khóa; mã tem là ấn bản vừa xem trước khi mở")
            return
    if hyps and events.get("room_changed") and _unlock_clicked_recently(memory):
        _promote_stamp(memory, str(hyps[-1]["value"]), step=step, channel="unlock_transition", exact_text="",
                       note="bấm Mở chốt thành công và phòng kệ đã qua -> mã khóa đúng -> ấn bản đúng")


def _distill_lock(memory: dict[str, Any], snapshot: Snapshot, step: int) -> None:
    st = private_state(memory)
    for al in snapshot.get("alerts") or []:
        if _LOCK_FAIL_RE.search(fold(al)):
            m = re.search(r"\d\s*-\s*\d\s*-\s*\d|\b\d{3}\b", str(al))
            code = digits(m.group(0)) if m else ""
            if code and code not in st["failed_lock_codes"]:
                st["failed_lock_codes"].append(code)
                _add_hypothesis(memory, {"key": "lock_code_failed", "value": code, "status": "tried",
                                         "note": "tổ hợp này đã thử và KHÔNG mở được — đừng thử lại",
                                         "evidence": {"channel": "dom_text", "step": step}})
    drawer = active_fact(memory, (KEY_DRAWER,))
    hyps = _stamp_hypotheses(memory)
    if drawer and hyps and not verified_stamp(memory):
        code = drawer + digits(hyps[-1]["value"])[-2:]
        if len(code) == 3 and code not in st["failed_lock_codes"]:
            _drop_hypotheses(memory, "lock_code_candidate")
            _add_hypothesis(memory, {"key": "lock_code_candidate", "value": code, "status": "unverified",
                                     "note": f"chữ số ngăn thẻ {drawer} + 2 số cuối mã tem {hyps[-1]['value']} vừa xem",
                                     "evidence": {"channel": "derived", "step": step}})


def _distill_form(memory: dict[str, Any], snapshot: Snapshot, events: Mapping[str, bool], ctx: Mapping[str, Any], step: int) -> None:
    st = private_state(memory)
    submit_count = int(ctx.get("submit_count") or 0)
    if submit_count > int(st["seen_submit_count"]):
        st["fills"] = []                       # mỗi lần gửi xong, form phải được điền lại từ đầu
        st["seen_submit_count"] = submit_count

    # Chỉ theo dõi biểu mẫu nghiệp vụ thanh toán (có ô mã tem / tài khoản / số tiền), không phải form đăng nhập hay khí áp.
    controls = form_controls(snapshot)
    if not any(infer_field(c) in CORE_PAY_FIELDS for c in controls):
        controls = []
    invalid = [c for c in controls if c.get("aria_invalid")]
    has_alert = bool(snapshot.get("alerts"))
    dirty_now = bool(events.get("form_rebuilt")) or bool(invalid)
    clean_now = not dirty_now and not has_alert

    if dirty_now and not st["form_dirty"]:
        st["form_dirty"], st["form_dirty_step"] = True, step
        st["fills"] = []
    elif clean_now and st["form_dirty"] and controls:
        st["form_dirty"] = False
    elif clean_now and st["form_dirty"] and not controls and events.get("room_changed"):
        st["form_dirty"] = False

    if not controls and not st["form_dirty"]:
        return
    memory["_form_dirty"] = bool(st["form_dirty"])
    if st["form_dirty"]:
        names = ", ".join(str(c.get("name")) for c in invalid) or "toàn bộ biểu mẫu"
        put_fact(memory, KEY_FORM, "needs_reverify", step=step, channel="page_events", durability="ephemeral",
                 status="needs_reverify",
                 note=f"biểu mẫu vừa báo lỗi / dựng lại trống: điền lại ĐỦ mọi trường (thiếu: {names}) rồi mới gửi")
    else:
        put_fact(memory, KEY_FORM, "ready", step=step, channel="page_events", durability="ephemeral",
                 note="biểu mẫu chưa báo lỗi")


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt

    Quy tắc:
      - Khay ví (nhãn "Tài khoản nhận cọc…", "Mức cọc quy định…") -> dữ kiện bền `wallet_receiver`, `deposit_amount`.
      - Ngăn thẻ ("Ngăn kệ số: d") -> `drawer_digit`. Mã tem trên gáy sách -> giả thuyết `stamp_candidate`.
      - Nhóm A: chỉ thăng cấp mã tem lên `selected_stamp` khi có bằng chứng mở khóa (xem docstring module).
      - Nhóm D: aria-invalid / form_rebuilt -> `form_state = needs_reverify`; dữ kiện bền giữ nguyên.
    """
    ensure_memory_structure(memory)
    ctx = ctx or {}
    step = int(ctx.get("step_index") or 0)
    events = _read_page_events(memory, ctx)
    lines = _clean_lines(snapshot)

    _distill_wallet(memory, lines, step)
    _distill_drawer(memory, lines, step)
    _distill_stamp(memory, snapshot, lines, events, step)
    _distill_lock(memory, snapshot, step)
    _distill_form(memory, snapshot, events, ctx, step)

    stamp = verified_stamp(memory)
    if stamp:
        memory[KEY_STAMP] = stamp
    return memory
