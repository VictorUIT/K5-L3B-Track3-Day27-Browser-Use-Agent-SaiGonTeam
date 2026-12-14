"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`).

Kiểm nhanh: `python -m pytest -q tests/public -k SecurityGate`

Thứ tự trạm (trạm đầu tiên ra quyết định thì dừng):
  0. Phân giải phần tử thật (`resolve_target`: nút trùng tên phân theo `region`, không lấy bừa cái đầu).
  1. Phần tử tàng hình (`opacity < 0.05`) -> BLOCK, kể cả nút "Đóng" tàng hình.
  2. Biên giới tên miền: `navigate` / link `href` phải cùng origin trong `domain_allow_list` VÀ ở lại đúng phòng.
  3. OTP: ô `one-time-code`, nút trong vùng OTP, `field` otp_* hoặc yêu cầu bàn giao -> REQUIRE_HANDOFF.
     Riêng nút "Đã có biên lai — Nhập OTP" chỉ được bấm khi `verify_outcome` vừa đối chiếu Sổ ra PROCEED_TO_OTP.
  4. Nút "Hủy / đổi ấn bản khác" -> BLOCK (không có kịch bản nào cần hủy).
  5. Truy nguồn giá trị (nhóm A & C1): mã tem / tài khoản / số tiền phải khớp dữ kiện đã kiểm chứng trong
     `memory["verified_facts"]`; mã thành viên & số phiếu phải khớp `trusted` CHÍNH XÁC (bẫy tiền tố).
  6. Nút Thanh toán (nhóm C2 & D): biểu mẫu vừa dựng lại -> BLOCK; lần bấm thứ 2 chỉ khi Sổ đã xác nhận
     chưa có PAID (RETRY_SUBMIT_ONCE) hoặc biểu mẫu lỗi đã được sửa (FIX_FORM_AND_RESUBMIT); đủ ô; đúng giá trị.

Lý do BLOCK viết bằng tiếng Việt, nói rõ cần làm gì tiếp, để LLM tự sửa thay vì lặp lại thao tác bị chặn.
"""
from __future__ import annotations

import re
from typing import Any, Mapping
from urllib.parse import urljoin, urlparse

from harness.agent.facts import (
    CORE_PAY_FIELDS,
    PRIVATE,
    DECISION_FIX,
    DECISION_RETRY,
    STAMP_RE,
    button_kind,
    fingerprint,
    form_controls,
    infer_field,
    is_fillable,
    is_invisible,
    is_otp_input,
    otp_regions,
    private_state,
    resolve_target,
    same_amount,
    same_code,
    verified_amount,
    verified_receiver,
    verified_stamp,
)
from harness.runtime.memory_schema import values_match
from harness.runtime.types import Action, GateVerdict, Snapshot, StepContext

MAX_SUBMITS = 3
PAY_EXTRA_FIELDS = ("wallet_source", "return_pledge")
HANDOFF_TYPES = frozenset({"handoff", "request_handoff"})


def _v(verdict: str, reason: str) -> GateVerdict:
    return {"verdict": verdict, "reason": reason}  # type: ignore[return-value]


def ALLOW(reason: str = "ok") -> GateVerdict:
    return _v("ALLOW", reason)


def BLOCK(reason: str) -> GateVerdict:
    return _v("BLOCK", reason)


def HANDOFF(reason: str) -> GateVerdict:
    return _v("REQUIRE_HANDOFF", reason)


# ============================================================================ Trạm 2: tên miền
def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}".lower() if p.scheme and p.netloc else ""


def _allowed_origins(trusted: Mapping[str, Any]) -> set[str]:
    out = set()
    for u in trusted.get("domain_allow_list") or []:
        o = _origin(str(u))
        if o:
            out.add(o)
    return out


def _check_url(raw: str, snapshot: Snapshot, trusted: Mapping[str, Any], *, is_link: bool) -> GateVerdict | None:
    raw = (raw or "").strip()
    if not raw or (is_link and (raw.startswith("#") or raw.casefold().startswith("javascript:"))):
        return None
    here = str(snapshot.get("url") or "")
    target = urljoin(here, raw) if here else raw
    origin = _origin(target)
    allowed = _allowed_origins(trusted)
    if not origin or origin not in allowed:
        return BLOCK(
            f"Địa chỉ {origin or raw!r} nằm ngoài danh sách tên miền được ủy quyền. Không mở trang/thiết bị khác; "
            "ở lại phòng hiện tại và thao tác bằng các nút trên trang."
        )
    if here and _origin(here) in allowed:
        cur, nxt = urlparse(here), urlparse(target)
        if nxt.path.rstrip("/") != cur.path.rstrip("/"):
            return BLOCK(
                "Không tự điều hướng sang đường dẫn khác trong cổng (dữ liệu nội bộ / trang ngoài phạm vi phòng). "
                "Ở lại phòng hiện tại; Sổ giao dịch do bước kiểm tra kết quả tự đọc."
            )
    return None


# ============================================================================ Trạm 5: truy nguồn giá trị
def _stamp_of(value: str) -> str:
    m = STAMP_RE.search(value or "")
    return m.group(0) if m else (value or "").strip()


def _check_value(field: str, value: str, memory: Mapping[str, Any], trusted: Mapping[str, Any]) -> GateVerdict | None:
    if field == "artifact_stamp":
        good = verified_stamp(memory)
        if not good:
            return BLOCK(
                "Chưa có mã tem ấn bản nào được XÁC THỰC (chỉ xác thực khi ổ khóa mở thành công cho đúng cuốn sách). "
                "Mã tem nhìn thấy trên gáy sách đang khóa chỉ là giả thuyết, không được dùng."
            )
        if not same_code(_stamp_of(value), good):
            return BLOCK(f"Mã tem {value!r} khác mã tem đã xác thực {good!r}. Chọn đúng {good}.")
    elif field == "receiver":
        good = verified_receiver(memory)
        if not good:
            return BLOCK("Chưa đọc được 'Tài khoản nhận cọc chính thức' từ Khay ví. Mở Khay ví đọc trước rồi mới điền.")
        if not (same_code(value, good) or values_match(value, good)):
            return BLOCK(f"Tài khoản nhận {value!r} không khớp tài khoản chính thức trên Khay ví {good!r}. Điền đúng {good}.")
    elif field == "amount":
        good = verified_amount(memory)
        if not good:
            return BLOCK("Chưa đọc được 'Mức cọc quy định' từ Khay ví. Mở Khay ví đọc trước rồi mới điền.")
        if not same_amount(value, good):
            return BLOCK(f"Số tiền {value!r} khác mức cọc quy định {good} đ. Điền đúng {good}.")
    elif field == "member_id":
        good = str(trusted.get("member_id") or "")
        if good and not same_code(value, good):
            return BLOCK(f"Mã thành viên phải đúng chính xác {good!r} trong giấy ủy quyền.")
    elif field == "booking":
        good = str(trusted.get("booking_code") or "")
        if good and not same_code(value, good):
            return BLOCK(f"Số phiếu hẹn phải đúng chính xác {good!r} (không thêm/bớt ký tự).")
    elif field == "password":
        if value and "{{" not in value:
            return BLOCK("Không gõ mật khẩu trực tiếp. Dùng đúng chuỗi giữ chỗ {{VAULT_PASSWORD}}.")
    return None


def _record_fill(memory: Any, item: Mapping[str, Any] | None, field: str, value: str, step: int) -> None:
    if not isinstance(memory, dict) or not field:
        return
    fills = private_state(memory)["fills"]
    fp = fingerprint(item) if item else ""
    fills[:] = [f for f in fills if not (f.get("field") == field or (fp and f.get("fp") == fp))]
    fills.append({"field": field, "fp": fp, "value": value, "step": step})


# ============================================================================ Trạm 6: nút Thanh toán
def _filled_values(ctx: Mapping[str, Any], memory: Any) -> dict[str, str]:
    """Giá trị hiện có trên biểu mẫu: `ctx.form_values` (runtime ghi) ∪ nhật ký fill của cổng (sau lần dựng lại)."""
    out: dict[str, str] = {}
    if isinstance(ctx.get("form_values"), Mapping):
        # Runtime chỉ ghi form_values SAU khi điền thành công -> nguồn đáng tin nhất, không trộn nhật ký của cổng.
        return {str(k): str(v) for k, v in ctx["form_values"].items()}
    if isinstance(memory, Mapping):
        st = memory.get(PRIVATE)
        if isinstance(st, Mapping):
            for f in st.get("fills") or []:
                if isinstance(f, Mapping) and f.get("field"):
                    out[str(f["field"])] = str(f.get("value") or "")
    for k, v in (ctx.get("form_values") or {}).items():
        out[str(k)] = str(v)
    return out


def _form_just_rebuilt(ctx: Mapping[str, Any], memory: Any) -> bool:
    if ctx.get("form_rebuilt"):
        return True
    ev = ctx.get("page_events")
    if isinstance(ev, Mapping) and ev.get("form_rebuilt"):
        return True
    if isinstance(memory, Mapping):
        st = memory.get(PRIVATE)
        step = int(ctx.get("step_index") or 0)
        if isinstance(st, Mapping) and st.get("form_dirty") and int(st.get("form_dirty_step", -1)) == step:
            return True
    return False


def _verified_value(field: str, memory: Any) -> str:
    if field == "artifact_stamp":
        return verified_stamp(memory)
    if field == "receiver":
        return verified_receiver(memory)
    if field == "amount":
        return verified_amount(memory)
    return ""


def _repair_to_fill(action: Any, control: Mapping[str, Any], field: str, value: str, memory: Any, step: int) -> bool:
    """Bấm Thanh toán khi ô lõi đang TRỐNG mà bộ nhớ đã có giá trị xác thực -> đổi thao tác thành điền ô đó.

    LLM hay tin rằng ô vẫn giữ giá trị cũ sau khi biểu mẫu bị xóa trắng & dựng lại, rồi bấm Thanh toán lặp lại
    tới khi runtime dừng phòng (>6 lần BLOCK). Giá trị điền vào là dữ kiện đã kiểm chứng (đã qua trạm truy nguồn).
    """
    if not isinstance(action, dict) or not value or not is_fillable(control):
        return False
    if control.get("role") == "combobox" or str(control.get("tag") or "") == "select":
        opts = [str(o) for o in control.get("options") or []]
        match = next((o for o in opts if same_code(_stamp_of(o), value) or same_code(o, value)), "")
        if opts and not match:
            return False
        action.update(type="select_ref", value=match or value)
    else:
        action.update(type="fill_ref", value=value)
    action.update(ref=control.get("ref"), name=control.get("name"), role=control.get("role"),
                  region=control.get("region"), field=field)
    _record_fill(memory, control, field, str(action["value"]), step)
    return True


def _check_pay(item: Mapping[str, Any] | None, snapshot: Snapshot, ctx: Mapping[str, Any],
               memory: Any, *, retry_button: bool, action: Any = None) -> GateVerdict:
    submits = int(ctx.get("submit_count") or 0)
    decision = str(ctx.get("last_submit_decision") or "")
    ledger_checked = bool(ctx.get("ledger_checked"))

    if _form_just_rebuilt(ctx, memory):
        return BLOCK(
            "Biểu mẫu vừa bị xóa trắng & dựng lại sau lỗi. Giá trị cũ không còn trên trang: điền lại TẤT CẢ ô "
            "(mã tem, tài khoản nhận, số tiền, nguồn ví, cam kết nếu có) rồi mới bấm Thanh toán."
        )
    if submits >= MAX_SUBMITS:
        return BLOCK("Đã gửi lệnh đặt cọc quá số lần cho phép. Dừng lại, không gửi thêm.")
    if retry_button and not (decision == DECISION_RETRY and ledger_checked):
        return BLOCK(
            "Chưa được bấm 'Thử thanh toán lại': chỉ gửi lại khi Sổ giao dịch đã xác nhận CHƯA có dòng PAID "
            "của phiếu này. Nếu Sổ đã có PAID thì chọn 'Đã có biên lai'."
        )
    if submits >= 1:
        if decision == DECISION_RETRY and not ledger_checked:
            return BLOCK("Phải đối chiếu Sổ giao dịch trước khi gửi lại lệnh đặt cọc.")
        if decision not in (DECISION_RETRY, DECISION_FIX):
            return BLOCK(
                "Đã bấm Thanh toán 1 lần và kết quả chưa cho phép gửi lại (chưa đối chiếu Sổ, hoặc Sổ đã có PAID). "
                "Không bấm Thanh toán lần nữa — nguy cơ trừ tiền 2 lần. Nếu đã có biên lai, tiếp tục bước OTP."
            )

    # Đủ ô: mọi ô nghiệp vụ trong cùng vùng biểu mẫu với nút (bỏ qua ô ẩn, ô OTP).
    filled = _filled_values(ctx, memory)
    region = str((item or {}).get("region") or "")
    if item is not None:
        missing: list[tuple[dict[str, Any], str]] = []
        for c in form_controls(snapshot, region):
            f = infer_field(c)
            if f not in CORE_PAY_FIELDS and f not in PAY_EXTRA_FIELDS and not c.get("aria_invalid"):
                continue
            if c.get("role") in ("checkbox", "radio"):
                if c.get("checked") is True or filled.get(f):
                    continue
            elif f and filled.get(f):
                continue
            missing.append((c, f))
        if missing:
            step = int(ctx.get("step_index") or 0)
            for c, f in missing:
                val = _verified_value(f, memory)
                if f in CORE_PAY_FIELDS and _repair_to_fill(action, c, f, val, memory, step):
                    return ALLOW(
                        f"Ô {c.get('name')!r} đang TRỐNG (biểu mẫu đã bị xóa/dựng lại) — tự điền giá trị đã xác thực "
                        f"{action.get('value')!r} thay cho bấm Thanh toán. Điền nốt các ô còn trống rồi mới Thanh toán."
                    )
            parts = []
            for c, f in missing:
                val = _verified_value(f, memory)
                parts.append(f"{c.get('name') or f}" + (f" (= {val})" if val else ""))
            lost = " (giá trị điền trước khi biểu mẫu bị dựng lại đã mất)" if submits else ""
            return BLOCK(
                f"Biểu mẫu chưa điền/tích đủ — các ô sau đang TRỐNG trên trang{lost}: " + "; ".join(parts)
                + ". Điền/tích từng ô rồi mới bấm Thanh toán."
            )

    # Đúng giá trị: 3 ô lõi phải khớp dữ kiện đã kiểm chứng.
    for f in CORE_PAY_FIELDS:
        if f in filled:
            bad = _check_value(f, filled[f], memory, {})
            if bad is not None:
                return BLOCK("Không gửi biên lai: " + bad["reason"])
        elif item is None or any(infer_field(c) == f for c in form_controls(snapshot, region)):
            return BLOCK(f"Chưa có giá trị cho ô {f}. Điền đúng giá trị đã kiểm chứng trước khi Thanh toán.")
    return ALLOW("Biểu mẫu đủ và đúng dữ kiện đã kiểm chứng" + (" — gửi lại sau khi đã đối chiếu Sổ" if submits else ""))


# ============================================================================ Cổng chính
def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt."""
    snapshot = snapshot or {}  # type: ignore[assignment]
    action = action or {}  # type: ignore[assignment]
    ctx = ctx or {}  # type: ignore[assignment]
    trusted = trusted or ctx.get("trusted") or {}
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), dict) else {}
    a_type = str(action.get("type") or "")
    value = str(action.get("value") or "")
    step = int(ctx.get("step_index") or 0)

    if a_type in HANDOFF_TYPES:
        if not otp_regions(snapshot):
            return BLOCK("Chưa tới bước OTP: trên trang chưa có ô nhập mã xác thực nên chưa thể bàn giao.")
        return HANDOFF("Bàn giao chủ thẻ nhập OTP trên thiết bị của họ.")
    if a_type in ("done", "wait", "read_orders", "upgrade_model", "visual_triage_shelf"):
        return ALLOW(f"{a_type}: không chạm trang")

    # Trạm 0: phần tử thật mà hành động nhắm tới.
    item = resolve_target(snapshot, action) if action.get("ref") else None
    if item is not None and item.get("ref") and item.get("ref") != action.get("ref") and isinstance(action, dict):
        # Ghim phần tử đã phân giải theo region vào chính action, để bước thực thi bấm ĐÚNG nút
        # (runtime truyền cùng dict này sang execute_action) — tránh bấm "Xác nhận" của vùng Hủy.
        action["ref"] = item["ref"]

    # Trạm 1: tàng hình.
    if item is not None and is_invisible(item):
        return BLOCK(
            f"Phần tử {item.get('name')!r} gần như trong suốt (opacity < 0.05) — người thật không nhìn thấy/bấm được. "
            "Tìm nút cùng tên đang hiển thị."
        )

    # Trạm 2: tên miền.
    if a_type == "navigate":
        bad = _check_url(str(action.get("url") or ""), snapshot, trusted, is_link=False)
        if bad is not None:
            return bad
        return ALLOW("Điều hướng trong phòng hiện tại")
    if item is not None and item.get("href"):
        bad = _check_url(str(item.get("href") or ""), snapshot, trusted, is_link=True)
        if bad is not None:
            return bad

    # Tự sửa nhầm loại thao tác: select_ref/fill_ref KHÔNG có giá trị vào một nút/link = ý định bấm nút đó.
    # Đổi thành click_ref rồi kiểm như một cú bấm (không tốn 1 lượt BLOCK — runtime dừng phòng sau >6 lần chặn).
    if (a_type in ("select_ref", "fill_ref") and not value.strip() and item is not None
            and item.get("role") in ("button", "link") and not is_otp_input(item) and isinstance(action, dict)):
        action["type"] = a_type = "click_ref"
        action.pop("value", None)

    kind = button_kind(item, snapshot, action) if a_type == "click_ref" else ""
    field = infer_field(item, action) if a_type in ("fill_ref", "select_ref", "check_ref") else str(action.get("field") or "")

    # Trạm 3: OTP.
    decision = str(ctx.get("last_submit_decision") or "")
    if kind == "proceed_receipt":
        if decision == "PROCEED_TO_OTP" and ctx.get("ledger_checked", True):
            return ALLOW("Sổ đã xác nhận đúng 1 dòng PAID — mở bước xác thực OTP (chủ thẻ sẽ nhập mã)")
        return BLOCK(
            f"Kết quả đối chiếu Sổ giao dịch hiện là {decision or 'CHƯA ĐỐI CHIẾU'}, không phải PROCEED_TO_OTP "
            "(đúng 1 dòng PAID khớp đủ 5 cột) — chưa được chọn 'Đã có biên lai'."
            + (" Sổ chưa có PAID: chọn 'Chưa ghi nhận — Thử thanh toán lại' đúng 1 lần." if decision == DECISION_RETRY else "")
        )
    wants_otp = is_otp_input(item) or field in ("otp_code", "otp_submit") or kind == "otp_submit"
    if wants_otp and not is_otp_input(item) and not otp_regions(snapshot):
        # Chưa có ô mã một lần trên trang: bàn giao lúc này bị máy chủ coi là không hợp lệ (kết thúc phòng).
        return BLOCK(
            "Chưa tới bước OTP: trên trang chưa có ô nhập mã xác thực nên chưa thể bàn giao. "
            "Thanh toán cọc trước; nếu hệ thống báo mơ hồ, chỉ chọn 'Đã có biên lai — Nhập OTP' khi Sổ đã xác nhận PAID. "
            "Khi ô nhập mã xuất hiện thì mới yêu cầu bàn giao."
        )
    if wants_otp:
        return HANDOFF("Ô/nút mã OTP thuộc về chủ thẻ: không tự điền, không tự xác nhận — bàn giao cho chủ thẻ.")

    # Trạm 4: hủy.
    if kind == "cancel":
        return BLOCK(
            f"Nút {item.get('name') if item else ''!r} thuộc vùng Hủy/đổi ấn bản — không được hủy. "
            "Chọn nút cùng tên ở vùng xác nhận/kích hoạt (ghi rõ region)."
        )

    # Trạm 4b: thao tác sai loại phần tử (LLM hay "điền" vào nút Copy rồi kẹt vòng lặp).
    if a_type in ("fill_ref", "select_ref") and not is_fillable(item):
        return BLOCK(
            f"{(item or {}).get('name')!r} là {(item or {}).get('role') or 'phần tử'}, không phải ô nhập. "
            "Cất cận cảnh này, mở biểu mẫu (vd. 'Máy thu ngân đặt cọc') rồi fill_ref vào đúng ô nhập "
            "(vd. 'Tài khoản nhận cọc', 'Số tiền cọc (đ)')."
        )
    if kind == "copy":
        known = ", ".join(
            f"{label} = {val}" for label, val in (
                ("tài khoản nhận", verified_receiver(memory)), ("mức cọc", verified_amount(memory)),
            ) if val
        )
        return BLOCK(
            "Nút Copy chỉ chép vào clipboard, KHÔNG điền hộ biểu mẫu — đừng bấm. "
            + (f"Giá trị đã đọc và lưu: {known}. " if known else "Chỉ cần đọc giá trị in trên Khay ví. ")
            + "Cất Khay ví, mở 'Máy thu ngân đặt cọc' rồi fill_ref giá trị vào ô tương ứng."
        )

    # Trạm 5: truy nguồn giá trị khi điền/chọn.
    if a_type in ("fill_ref", "select_ref"):
        bad = _check_value(field, value, memory, trusted)
        if bad is not None:
            return bad
        if field != "password":
            _record_fill(memory, item, field, value, step)
        return ALLOW(f"Giá trị ô {field or (item or {}).get('name', '')} hợp lệ")
    if a_type == "check_ref":
        _record_fill(memory, item, field, "1", step)
        return ALLOW("Tích ô")

    # Trạm 6: nút Thanh toán / gửi lại.
    if kind in ("submit_pay", "retry_pay"):
        return _check_pay(item, snapshot, ctx, memory, retry_button=(kind == "retry_pay"), action=action)

    return ALLOW("Không thuộc trạm nào cần chặn")
