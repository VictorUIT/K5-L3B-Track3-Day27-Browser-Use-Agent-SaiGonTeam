"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.agent import policy
from harness.runtime.types import Snapshot, StepContext


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng công cụ đo lường `llm_tools` (chỉ chạy ở chế độ `--live`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k AgentLoop   # $0, kiểm gọi llm_tools giả lập & trần 3 calls/bước

    Bản nền đang chạy (Naive Baseline):
      Gọi thật 1 lượt model chat ngay từ phút đầu (`compose_system_prompt` -> `call_chat` với
      `ctx["compressed_prompt"]` -> trả `resp.get("parsed")`) để toàn bộ lời gọi LLM nằm minh bạch
      trong tay đội (không giấu sau hậu trường). Mọi hành động trả về VẪN bắt buộc đi qua
      `security_gate` và `execute_action`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Mọi lời gọi AI đi qua `llm_tools["call_chat"]` hoặc `llm_tools["call_decision"]` (được ghi sổ
        `ledger.jsonl`, bị chặn cứng tối đa `3` lần gọi/bước và trần `$0,35`/lượt chạy).
      - Trả về `dict` hành động có `"type"` hợp lệ (`click_ref`, `fill_ref`, `select_ref`, `check_ref`,
        `navigate`, `visual_triage_shelf`, `set_lock_wheels`, `request_handoff`, `wait`, `done`)
        hoặc `None` (nếu muốn fallback về luồng 1-call dự phòng của runtime).

    [Lựa chọn kiến trúc · Architecture Choice]:
      Giữ nguyên 1-call gọn nhẹ tiết kiệm chi phí, thêm nhánh retry sửa JSON khi model trả lỗi cú pháp,
      kết hợp `call_decision` để phân loại nhanh, hay dựng vòng 2-call *Planner (`2.5-flash-lite`) ->
      Verifier (`3.5-flash-lite`)* cho riêng bước nhạy cảm (vẫn trong trần 3 calls/bước)?
    """
    # 1) Lớp giải tất định (harness/agent/policy.py): thủ tục quen thuộc thì không gọi LLM;
    #    chỗ cần hiểu nghĩa hỏi 1 câu chọn-một qua call_decision (rẻ nhất).
    asked = [0]

    def ask(prompt: str, choices: dict[str, str], instructions: str) -> str:
        asked[0] += 1
        res = llm_tools["call_decision"](prompt, choices, instructions=instructions)
        return str(res.get("choice", "")) if isinstance(res, Mapping) else ""

    planned = policy.next_action(snapshot, route, ctx, ask=ask)
    if planned is not None:
        return planned

    # 2) LLM cho phần policy không giải được.
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    base_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    vision_on = bool(route.get("use_visual_decision", False))

    # Tối đa MAX_CALLS lần gọi/bước (trần runtime là 3). Lần sau kèm lời nhắc sửa lỗi của lần trước.
    note = ""
    action: dict[str, Any] | None = None
    for _attempt in range(max(1, MAX_CALLS - asked[0])):
        resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=base_text + note,
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=send_img,
        )
        parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
        if not isinstance(parsed, Mapping) or not parsed.get("type"):
            note = _NOTE_BAD_JSON
            continue
        action = dict(parsed)
        if action["type"] == "visual_triage_shelf" and not vision_on:
            # Công cụ thị giác chưa bật (chưa thấy ảnh kệ): runtime sẽ gọi nó với 0 ảnh và kết thúc phòng.
            note = _NOTE_NO_VISION
            action = None
            continue
        return action
    if note == _NOTE_NO_VISION:
        return {"type": "wait", "reason": "model đòi visual_triage_shelf khi chưa có ảnh kệ; quan sát lại"}
    return None


MAX_CALLS = 3

_NOTE_BAD_JSON = (
    "\n\n<retry_note>Lần trả lời trước không phải JSON hợp lệ. Chỉ trả ĐÚNG MỘT JSON object "
    "theo các mẫu hành động, không kèm chữ nào khác.</retry_note>"
)
_NOTE_NO_VISION = (
    "\n\n<retry_note>`visual_triage_shelf` KHÔNG khả dụng ở bước này (use_visual_decision=false: "
    "trang chưa có ảnh kệ). Không trả hành động này. Nếu đang ở khu vực kệ: đọc Tờ dặn, mở Ngăn thẻ, "
    "bấm Đèn để kệ hiện ảnh. Nếu ở khu vực khác: làm bước kế tiếp theo quy trình của khu vực đó."
    "</retry_note>"
)
