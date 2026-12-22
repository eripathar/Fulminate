from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ClientRecord:
    gst_username: str
    client_id: str = ""
    gst_password: str = ""
    gstin: str = ""
    name: str = ""
    mobile: str = ""
    email: str = ""
    it_login: str = ""
    it_password: str = ""
    it_tds_login: str = ""
    it_tds_password: str = ""
    segments: tuple[str, ...] = ()
    num: int | None = None

    @property
    def username(self) -> str:
        """Temporary GST-name alias for legacy non-credential callers."""
        return self.gst_username

    @property
    def password(self) -> str:
        """Temporary pre-cutover alias; database metadata never uses this record."""
        return self.gst_password


@dataclass(frozen=True)
class ClientSaveResult:
    loaded_password_value: str
    password_manually_changed: bool
