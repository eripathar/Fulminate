"""Typed GST authentication facts shared by browser and sidecar workflows."""

from __future__ import annotations

from enum import StrEnum


class PortalAuthCondition(StrEnum):
    AUTHENTICATED = "authenticated"
    LOGIN_REQUIRED = "login_required"
    PASSWORD_EXPIRED = "password_expired"
    WRONG_PASSWORD = "wrong_password"
    CAPTCHA_REQUIRED = "captcha_required"
    AUTOMATION_REJECTED = "automation_rejected"
    BROWSER_CLOSED = "browser_closed"
    SESSION_LOST = "session_lost"


class PortalAuthRequiredError(RuntimeError):
    """A portal fact that requires user recovery, not a generic workflow error."""

    def __init__(self, condition: PortalAuthCondition, message: str) -> None:
        self.condition = condition
        super().__init__(message)


PASSWORD_EXPIRED_USER_MESSAGE = (
    "GST password expired. The browser remains open. Change the password in GST, "
    "save it in the client record, then start GST login again and restart this action."
)
