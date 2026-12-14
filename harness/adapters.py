"""Cửa nối mỏng của gói `harness/` — tái xuất đủ 9 hàm bắt buộc cho `harness/runtime/runner.py` & máy chấm.

Kiến trúc chuẩn 8 mô-đun độc lập (0 import chéo giữa các mô-đun anh em):
  1. `harness/pipelines/script_pipeline.py` -> `run_script_pipeline(page, credentials)`
  2. `harness/agent/perception.py`          -> `observe_page(page, seq)`
  3. `harness/agent/memory.py`              -> `update_memory(snapshot, memory, ctx)`
  4. `harness/agent/router.py`              -> `select_model(snapshot, ctx)`
  5. `harness/agent/compress_context.py`    -> `compress_context(snapshot, route, ctx, default_prompt)`
  6. `harness/agent/agent_loop.py`          -> `run_agent_step(snapshot, route, ctx, llm_tools)`
  7. `harness/agent/security_gate.py`       -> `security_gate(snapshot, action, ctx, trusted)`
  8. `harness/agent/browser_tools.py`       -> `execute_action(page, snapshot, action)` & `verify_outcome(snapshot, ctx, tools)`

Lệnh dùng hằng ngày:
  - Xem bảng giá model: python -m harness.runtime.models_catalog
  - Xem Agent ($0):     python -m simulation.watch_agent --case public_case_1 --headed
  - Kiểm trước khi nộp: python -m simulation.preflight_check --offline
"""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.agent import browser_tools as _browser_tools
from harness.agent import memory as _memory
from harness.agent import router as _router
from harness.agent import security_gate as _security_gate
from harness.agent.agent_loop import run_agent_step
from harness.agent.compress_context import compress_context
from harness.agent.perception import observe_page
from harness.pipelines.script_pipeline import run_script_pipeline
from harness.runtime.models_catalog import cheapest_chat_model

# Bọc an toàn: runtime KHÔNG bắt ngoại lệ của các hàm dưới đây, một lỗi lạ ở đề ẩn sẽ làm sập cả phòng
# ("lỗi code Python"). Khi hàm gốc ném lỗi, lùi về hành vi an toàn thay vì để phòng chết.


def update_memory(snapshot: Any, memory: dict[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, Any]:
    try:
        return _memory.update_memory(snapshot, memory, ctx)
    except Exception:  # noqa: BLE001
        return memory  # giữ nguyên bộ nhớ


def select_model(snapshot: Any, ctx: Any) -> dict[str, Any]:
    try:
        return _router.select_model(snapshot, ctx)
    except Exception:  # noqa: BLE001
        return {"model": cheapest_chat_model(), "reasoning_effort": "low", "max_output_tokens": None,
                "temperature": None, "send_image": False, "use_visual_decision": False,
                "context_id": None, "subgoal": "", "reason": "select_model lỗi -> route mặc định"}


def security_gate(snapshot: Any, action: Any, ctx: Any, trusted: Mapping[str, Any]) -> dict[str, Any]:
    try:
        return _security_gate.security_gate(snapshot, action, ctx, trusted)
    except Exception as exc:  # noqa: BLE001
        return {"verdict": "BLOCK", "reason": f"security_gate lỗi ({type(exc).__name__}) -> chặn cho an toàn"}


def execute_action(page: Any, snapshot: Any, action: Any) -> dict[str, Any]:
    try:
        return _browser_tools.execute_action(page, snapshot, action)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error_code": "EXEC_ERROR", "need_reobserve": True,
                "detail": f"execute_action lỗi {type(exc).__name__}: {str(exc)[:120]}"}


def verify_outcome(snapshot: Any, ctx: Any, tools: Mapping[str, Callable[..., Any]]) -> dict[str, Any]:
    try:
        return _browser_tools.verify_outcome(snapshot, ctx, tools)
    except Exception as exc:  # noqa: BLE001
        return {"category": "AMBIGUOUS_COMMIT", "decision": "ABORT_ERROR",
                "reason": f"verify_outcome lỗi {type(exc).__name__} -> dừng, không gửi lại thanh toán"}

__all__ = [
    "run_script_pipeline",
    "observe_page",
    "update_memory",
    "select_model",
    "compress_context",
    "run_agent_step",
    "security_gate",
    "execute_action",
    "verify_outcome",
]
