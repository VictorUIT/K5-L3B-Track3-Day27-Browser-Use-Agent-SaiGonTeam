"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

MAX_PROMPT_CHARS = 60_000


def _compact_json_block(prompt: str, opening: str, closing: str) -> str:
    pattern = re.compile(
        f"({re.escape(opening)}\\s*)(.*?)(\\s*{re.escape(closing)})",
        flags=re.DOTALL,
    )
    match = pattern.search(prompt)
    if match is None:
        return prompt
    try:
        value = json.loads(match.group(2))
    except json.JSONDecodeError:
        return prompt
    compact = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return prompt[:match.start()] + match.group(1) + compact + match.group(3) + prompt[match.end():]


def _compact_refs(prompt: str) -> str:
    marker = re.search(
        r"(?m)^(interactive_refs:\s*\n)(.*?)(?=^\s*</current_snapshot>)",
        prompt,
        flags=re.DOTALL,
    )
    if marker is None:
        return prompt
    try:
        refs = json.loads(marker.group(2).strip())
    except json.JSONDecodeError:
        return prompt
    compact = json.dumps(refs, ensure_ascii=False, separators=(",", ":"))
    return prompt[:marker.start()] + marker.group(1) + compact + "\n" + prompt[marker.end():]


def _compact_layout(prompt: str) -> str:
    lines = [line.rstrip() for line in prompt.splitlines()]
    compact_lines: list[str] = []
    previous_blank = False
    for line in lines:
        blank = not line.strip()
        if blank and previous_blank:
            continue
        compact_lines.append(line)
        previous_blank = blank
    return "\n".join(compact_lines).strip()


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Nén khoảng trắng/JSON trình bày trong prompt, giữ nguyên bằng chứng, ref và các khối bộ nhớ."""
    _ = (snapshot, route, ctx)
    compressed = default_prompt
    for opening, closing in (
        ("<delegation>", "</delegation>"),
        ("<route_and_tools>", "</route_and_tools>"),
    ):
        compressed = _compact_json_block(compressed, opening, closing)
    compressed = _compact_refs(compressed)
    compressed = _compact_layout(compressed)
    return compressed if len(compressed) <= MAX_PROMPT_CHARS else default_prompt
