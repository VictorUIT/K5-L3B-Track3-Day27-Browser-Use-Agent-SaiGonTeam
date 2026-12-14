"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import json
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
    note = ""
    for _attempt in range(asked, MAX_CALLS):
        response = call_chat(base_text + note)
        action, issue = _action_from_response(response)
        if action is None:
            note = f"\n\n<retry_note>{issue}. Trả về đúng một action JSON hợp lệ.</retry_note>"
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
