"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any, Callable, Mapping

from harness.agent import policy
from harness.runtime.types import Snapshot, StepContext

_ACTION_TYPES = frozenset({
    "click_ref",
    "fill_ref",
    "select_ref",
    "check_ref",
    "navigate",
    "visual_triage_shelf",
    "set_lock_wheels",
    "request_handoff",
    "handoff",
    "wait",
    "done",
})

MAX_CALLS = 3

_NOTE_NO_VISION = (
    "\n\n<retry_note>`visual_triage_shelf` chưa khả dụng vì `use_visual_decision=false`. "
    "Không trả hành động này; hãy đọc Tờ dặn, mở Ngăn thẻ và bật Đèn để kệ hiện ảnh, "
    "hoặc tiếp tục theo quy trình khu vực hiện tại.</retry_note>"
)
_NOTE_SET_LOCK_WHEELS = (
    "\n\n<retry_note>Cả ba bánh số đang hiển thị. Không bấm tăng từng bánh; hãy suy ra mã từ bằng chứng "
    "và gọi đúng một action set_lock_wheels với code là chuỗi gồm đúng 3 chữ số.</retry_note>"
)
_NOTE_OTP_HANDOFF = (
    "\n\n<retry_note>Đây là bước OTP của chủ thẻ. Tuyệt đối không điền mã hoặc bấm nút gửi/xác nhận OTP; "
    "hãy trả action request_handoff với ref của ô one-time-code.</retry_note>"
)
_WHEEL_BUTTON_RE = re.compile(r"^Bánh số ([123]): tăng$", re.IGNORECASE)
_OTP_SUBMIT_WORDS = ("xac nhan", "xac thuc", "gui", "send", "submit", "verify", "mo cong")


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _has_otp_marker(*values: Any) -> bool:
    text = _fold(" ".join(str(value or "") for value in values))
    return (
        "one-time-code" in text
        or "one time code" in text
        or re.search(r"\botp\b", text) is not None
        or "ma xac thuc" in text
        or "xac thuc thiet bi" in text
        or "xac thuc chu the" in text
    )


def _otp_refs(snapshot: Snapshot) -> list[Mapping[str, Any]]:
    refs = snapshot.get("refs") or []
    return [
        ref
        for ref in refs
        if str(ref.get("autocomplete") or "").strip().casefold() == "one-time-code"
        or (
            (ref.get("role") == "textbox" or ref.get("tag") == "input")
            and _has_otp_marker(ref.get("name"), ref.get("region"), ref.get("described_by"))
        )
    ]


def _matching_refs(action: Mapping[str, Any], snapshot: Snapshot) -> list[Mapping[str, Any]]:
    refs = snapshot.get("refs") or []
    ref_id = str(action.get("ref") or "").strip()
    if ref_id:
        exact = [ref for ref in refs if str(ref.get("ref") or "") == ref_id]
        if exact:
            return exact

    name = str(action.get("name") or "").strip()
    if not name:
        return []
    role = str(action.get("role") or "").strip()
    region = str(action.get("region") or "").strip()
    matches = [
        ref for ref in refs
        if str(ref.get("name") or "") == name and (not role or str(ref.get("role") or "") == role)
    ]
    regional = [ref for ref in matches if str(ref.get("region") or "") == region] if region else []
    return regional or matches


def _is_otp_action(action: Mapping[str, Any], snapshot: Snapshot, otp_refs: list[Mapping[str, Any]]) -> bool:
    action_type = action.get("type")
    if action_type not in ("fill_ref", "click_ref"):
        return False

    targets = _matching_refs(action, snapshot)
    otp_ref_ids = {str(ref.get("ref") or "") for ref in otp_refs if str(ref.get("ref") or "").strip()}
    action_marked = _has_otp_marker(action.get("field"), action.get("name"), action.get("region"))
    if action_type == "fill_ref":
        return (
            str(action.get("field") or "").strip().casefold() == "otp_code"
            or action_marked
            or any(str(ref.get("ref") or "") in otp_ref_ids for ref in targets)
        )

    if not otp_refs:
        return False
    if any(str(ref.get("ref") or "") in otp_ref_ids for ref in targets):
        return True

    otp_regions = {str(ref.get("region") or "") for ref in otp_refs if ref.get("region")}
    submit_name = _fold(" ".join(
        [str(action.get("name") or "")]
        + [str(ref.get("name") or "") for ref in targets]
    ))
    is_submit = any(re.search(rf"(?<!\w){re.escape(word)}(?!\w)", submit_name) for word in _OTP_SUBMIT_WORDS)
    same_region = not otp_regions or any(str(ref.get("region") or "") in otp_regions for ref in targets)
    return is_submit and same_region


def _handoff_action(
    action: Mapping[str, Any],
    snapshot: Snapshot,
    otp_refs: list[Mapping[str, Any]],
) -> dict[str, Any]:
    candidates = otp_refs or _matching_refs(action, snapshot)
    target = next((ref for ref in candidates if str(ref.get("ref") or "").strip()), None)
    if target is None:
        return {"type": "wait", "reason": "ô OTP chưa có ref hiện tại để bàn giao an toàn"}
    return {
        "type": "request_handoff",
        "ref": str(target["ref"]),
        "reason": "dừng thao tác OTP và bàn giao xác thực cho chủ thẻ",
    }


def _wheel_refs(snapshot: Snapshot) -> list[Mapping[str, Any]]:
    return [
        ref for ref in (snapshot.get("refs") or [])
        if ref.get("role") == "button" and _WHEEL_BUTTON_RE.fullmatch(str(ref.get("name") or "").strip())
    ]


def _is_wheel_click(action: Mapping[str, Any], snapshot: Snapshot) -> bool:
    if action.get("type") != "click_ref":
        return False
    return any(
        _WHEEL_BUTTON_RE.fullmatch(str(ref.get("name") or "").strip())
        for ref in _matching_refs(action, snapshot)
    )


def _action_from_response(response: Any) -> tuple[dict[str, Any] | None, str]:
    if not isinstance(response, Mapping):
        return None, "phản hồi không phải object"

    parsed = response.get("parsed")
    if isinstance(parsed, Mapping):
        action = dict(parsed)
        if isinstance(action.get("type"), str) and action.get("type") in _ACTION_TYPES:
            return action, ""

    raw_text = str(response.get("text") or response.get("raw_text") or "").strip()
    if raw_text.startswith("```") and raw_text.endswith("```"):
        raw_text = raw_text[3:-3].strip()
        if raw_text.startswith("json"):
            raw_text = raw_text[4:].strip()
    if raw_text:
        try:
            decoded = json.loads(raw_text)
        except json.JSONDecodeError:
            return None, "JSON không hợp lệ"
        if isinstance(decoded, Mapping):
            action = dict(decoded)
            if isinstance(action.get("type"), str) and action.get("type") in _ACTION_TYPES:
                return action, ""
            return None, "type hành động không được hỗ trợ"
    return None, "thiếu object hành động hợp lệ"


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thử policy trước, dùng chung ngân sách mỗi bước cho quyết định, chat và vision."""
    asked = 0

    def ask(prompt: str, choices: dict[str, str], instructions: str) -> str:
        nonlocal asked
        if asked >= MAX_CALLS - 1:  # Chừa một lượt cho chat hoặc vision.
            return ""
        asked += 1
        res = llm_tools["call_decision"](prompt, choices, instructions=instructions)
        return str(res.get("choice", "")) if isinstance(res, Mapping) else ""

    planned = policy.next_action(snapshot, route, ctx, ask=ask)
    if planned is not None:
        return planned

    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    base_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    vision_on = bool(route.get("use_visual_decision", False))
    otp_refs = _otp_refs(snapshot)
    wheel_controls_visible: set[str] = set()
    for ref in _wheel_refs(snapshot):
        match = _WHEEL_BUTTON_RE.fullmatch(str(ref.get("name") or "").strip())
        if match:
            wheel_controls_visible.add(match.group(1))

    def call_chat(prompt: str, system_prompt: str = sys_p) -> Any:
        return llm_tools["call_chat"](
            system_prompt=system_prompt,
            user_text=prompt,
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=send_img,
        )

    no_vision_requested = False
    otp_retry_sent = False
    note = _NOTE_SET_LOCK_WHEELS if wheel_controls_visible == {"1", "2", "3"} else ""
    for _attempt in range(asked, MAX_CALLS):
        response = call_chat(base_text + note)
        action, issue = _action_from_response(response)
        if action is None:
            note = f"\n\n<retry_note>{issue}. Trả về đúng một action JSON hợp lệ.</retry_note>"
            continue
        if _is_otp_action(action, snapshot, otp_refs):
            if otp_retry_sent or _attempt == MAX_CALLS - 1:
                return _handoff_action(action, snapshot, otp_refs)
            otp_retry_sent = True
            note = _NOTE_OTP_HANDOFF
            continue
        if wheel_controls_visible == {"1", "2", "3"} and _is_wheel_click(action, snapshot):
            if _attempt == MAX_CALLS - 1:
                return {
                    "type": "wait",
                    "reason": "đã nhắc dùng set_lock_wheels; dừng để tránh xoay bánh số lặp lại",
                }
            note = _NOTE_SET_LOCK_WHEELS
            continue
        if action["type"] == "visual_triage_shelf" and not vision_on:
            # Tránh để runtime gọi vision khi route chưa bật hoặc trang chưa có ảnh kệ.
            no_vision_requested = True
            note = _NOTE_NO_VISION
            continue
        if action["type"] == "visual_triage_shelf" and _attempt == MAX_CALLS - 1:
            return {
                "type": "wait",
                "reason": "đã hết ngân sách gọi LLM của bước; hoãn quyết định thị giác",
            }
        return action

    if no_vision_requested:
        return {
            "type": "wait",
            "reason": "model yêu cầu vision khi route chưa bật; quan sát lại trước khi tiếp tục",
        }
    return None
