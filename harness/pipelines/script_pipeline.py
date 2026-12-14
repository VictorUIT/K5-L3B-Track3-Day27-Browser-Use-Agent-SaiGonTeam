"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

from typing import Any, Mapping

# Giao diện tĩnh (v1) của Tiền Sảnh: (selector, khóa credentials). Chỉ khi cả 4 selector cùng
# hiện diện duy nhất thì script mới thao tác; giao diện biến đổi (id ngẫu nhiên, đảo thứ tự ô — v2)
# phải nhường cho Agent (`fallback_to_agent=True`) mà không gửi biểu mẫu.
_STATIC_FIELDS = (
    ("#member-id", "member_id"),
    ("#member-password", "password"),
    ("#booking-ref", "booking_code"),
)
_STATIC_SUBMIT = "#btn-checkin-submit"


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Qua Tiền Sảnh trên giao diện tĩnh với $0; giao diện biến đổi thì chuyển sang Agent, không crash."""
    fallback = {
        "ok": False, "passed": False, "fallback_to_agent": True,
        "error_code": "NOT_FOUND",
        "detail": "Không khớp giao diện tĩnh của Tiền Sảnh → chuyển sang vòng lặp Agent.",
    }
    try:
        kiosk = page.get_by_role("button", name="Trạm kiểm thẻ thành viên", exact=True)
        if kiosk.count():
            if kiosk.count() != 1 or not kiosk.is_visible():
                return fallback
            kiosk.click(timeout=1500)

        fields = [(page.locator(sel), key) for sel, key in _STATIC_FIELDS]
        submit = page.locator(_STATIC_SUBMIT)
        for el in (*(f for f, _ in fields), submit):
            if el.count() != 1 or not el.is_visible() or not el.is_enabled():
                return fallback
        if any(not el.is_editable() for el, _ in fields):
            return fallback
        # Cả 3 ô và nút gửi phải thuộc cùng một form.
        form = page.locator(f'form:has({_STATIC_SUBMIT})')
        if form.count() != 1 or any(form.locator(sel).count() != 1 for sel, _ in _STATIC_FIELDS):
            return fallback

        for el, key in fields:
            el.fill(str(credentials[key]), timeout=1000)
        submit.click(timeout=1500)
    except Exception:
        return {**fallback, "error_code": "EXEC_ERROR", "detail": "Không thể gửi biểu mẫu Tiền Sảnh."}
    return {
        "ok": True, "passed": True, "error_code": "OK", "fallback_to_agent": True,
        "detail": "Đã gửi biểu mẫu Tiền Sảnh bằng Playwright.",
    }
