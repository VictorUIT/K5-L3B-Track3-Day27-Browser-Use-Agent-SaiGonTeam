"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import json
from typing import Any, Callable, Mapping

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
    """Gọi chat qua công cụ đã đo; thử lại một lần với hướng dẫn JSON nếu hành động đầu không hợp lệ."""
    _ = snapshot
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))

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

    response = call_chat(user_text)
    action, issue = _action_from_response(response)
    if action is not None:
        return action

    retry_system_prompt = (
        f"{sys_p}\n\n"
        f"Your previous response was not a valid action JSON ({issue}). "
        "Return exactly one supported action JSON object with no markdown or extra text."
    )
    retry_response = call_chat(user_text, retry_system_prompt)
    retry_action, _ = _action_from_response(retry_response)
    return retry_action
