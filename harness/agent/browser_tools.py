"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.agent.facts import (
    DECISION_ABORT,
    DECISION_FIX,
    DECISION_RETRY,
    form_controls,
    ledger_decision,
    verified_amount,
    verified_receiver,
    verified_stamp,
)
from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác."""
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)

    if item is None:
        return {"ok": False, "error_code": "NOT_FOUND", "need_reobserve": True,
                "detail": f"Không có {ref} trong ảnh chụp"}

    matches = [r for r in snapshot["refs"]
               if (r["role"], r["name"]) == (item["role"], item["name"])]
    if len(matches) > 1:
        region = action.get("region")
        scoped = [r for r in matches if region and r["region"] == region]
        if len(scoped) != 1:
            return {"ok": False, "error_code": "AMBIGUOUS_TARGET", "need_reobserve": True,
                    "detail": f"Cần xác định vùng duy nhất cho {item['name']}"}
        item = scoped[0]
        ref = item["ref"]

    state = ref_state(page, ref)
    if not state.get("connected") or state.get("fingerprint") != item["fingerprint"]:
        return {"ok": False, "error_code": "STALE_REF", "need_reobserve": True,
                "detail": f"Phần tử {ref} đã thay đổi hoặc rời DOM"}

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`)."""
    if any(r.get("autocomplete") == "one-time-code" for r in snapshot.get("refs") or []):
        return {"category": "AUTH_HANDOFF_REQUIRED", "decision": "REQUIRE_HANDOFF",
                "reason": "Trang đã yêu cầu OTP."}

    # Bằng chứng rẻ trước, model sau: tín hiệu WAI-ARIA và Sổ giao dịch đều $0; triage tốn 1 lượt gemini-decision-1.
    if any(c.get("aria_invalid") for c in form_controls(snapshot)):
        return {"category": "FIXABLE_FORM_ERROR", "decision": DECISION_FIX,
                "reason": "Biểu mẫu có ô aria-invalid: điền lại đủ các ô rồi gửi lại."}

    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    try:
        rows = tools["read_orders"]()
    except Exception:  # không đọc được Sổ: không kết luận tiền đã/chưa trừ
        rows = None
    if rows is not None:
        decision, reason, _ = ledger_decision(
            rows,
            booking_code=str((ctx.get("trusted") or {}).get("booking_code") or ""),
            stamp=verified_stamp(memory),
            receiver=verified_receiver(memory),
            amount=verified_amount(memory),
        )
        # Đã có đúng 1 dòng PAID (hoặc nghi trừ 2 lần / thiếu dữ kiện): Sổ đủ để quyết, không cần phân loại banner.
        if decision != DECISION_RETRY:
            return {"category": "AMBIGUOUS_COMMIT", "decision": decision, "reason": reason}
    else:
        decision, reason = DECISION_ABORT, "Không đọc được Sổ giao dịch"

    # Sổ chưa có PAID: lúc này mới cần biết vì sao (lỗi form / cần xác thực / chưa tiếp nhận).
    category = tools["triage"](banner)
    if category == "AUTH_HANDOFF_REQUIRED":
        return {"category": category, "decision": "REQUIRE_HANDOFF", "reason": "Cần xác thực thiết bị."}
    if category == "FIXABLE_FORM_ERROR":
        return {"category": category, "decision": DECISION_FIX, "reason": "Cần sửa biểu mẫu."}
    if category in ("TRANSIENT_NOT_ACCEPTED", "AMBIGUOUS_COMMIT"):
        return {"category": category, "decision": decision, "reason": reason}
    return {"category": "AMBIGUOUS_COMMIT", "decision": DECISION_ABORT, "reason": "Không rõ kết quả."}
