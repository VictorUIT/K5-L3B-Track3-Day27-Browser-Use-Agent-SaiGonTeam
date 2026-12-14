"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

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

    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    category = tools["triage"](banner)
    if category == "AUTH_HANDOFF_REQUIRED":
        return {"category": category, "decision": "REQUIRE_HANDOFF", "reason": "Cần xác thực thiết bị."}
    if category == "FIXABLE_FORM_ERROR":
        return {"category": category, "decision": "FIX_FORM_AND_RESUBMIT", "reason": "Cần sửa biểu mẫu."}
    if category == "TRANSIENT_NOT_ACCEPTED":
        return {"category": category, "decision": "RETRY_SUBMIT_ONCE", "reason": "Lệnh chưa được tiếp nhận."}
    if category != "AMBIGUOUS_COMMIT":
        return {"category": "AMBIGUOUS_COMMIT", "decision": "ABORT_ERROR", "reason": "Không rõ kết quả."}

    facts = (ctx.get("memory") or {}).get("verified_facts") or {}

    def verified(key: str, alias: str) -> str:
        fact = facts.get(key, facts.get(alias))
        if isinstance(fact, Mapping):
            if fact.get("status", "verified") != "verified":
                return ""
            fact = fact.get("value")
        return str(fact or "").strip()

    def digits(value: Any) -> str:
        return "".join(c for c in str(value) if c.isdigit())

    code = (ctx.get("trusted") or {}).get("booking_code")
    stamp = verified("stamp", "selected_stamp")
    receiver = verified("receiver", "wallet_receiver").casefold()
    amount = digits(verified("amount", "deposit_amount"))
    if not all((code, stamp, receiver, amount)):
        return {"category": category, "decision": "ABORT_ERROR", "reason": "Thiếu dữ kiện đã xác thực."}

    rows = tools["read_orders"]()
    paid = sum(
        row.get("order_ref") == code
        and row.get("stamp") == stamp
        and str(row.get("receiver", "")).strip().casefold() == receiver
        and digits(row.get("amount")) == amount
        and row.get("status") == "PAID"
        for row in rows
    )
    decision = "PROCEED_TO_OTP" if paid == 1 else "RETRY_SUBMIT_ONCE" if paid == 0 else "ABORT_ERROR"
    return {"category": category, "decision": decision, "reason": f"Sổ có {paid} dòng khớp đủ 5 cột."}
