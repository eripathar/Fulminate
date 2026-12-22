"""Trusted Windows display for an initial administrator password."""
from __future__ import annotations

import ctypes
import os


def confirm_fresh_install() -> bool:
    if os.name != "nt":
        return False
    try:
        return ctypes.windll.user32.MessageBoxW(
            None,
            "Is this a new Fulminate installation? If you have used Fulminate before, select No and restore your original account database.",
            "Fulminate first-time setup", 0x134,
        ) == 6
    except (OSError, AttributeError):
        return False


def display_initial_password(password: str, username: str = "63N") -> bool:
    if os.name != "nt":
        return False
    try:
        # MessageBoxW allows the dialog text to be copied with Ctrl+C.
        message = ("Administrator username: " + username + "\n\nTemporary password:\n" + password +
                   "\n\nPress Ctrl+C to copy this dialog. Save the password before selecting OK. "
                   "You must change it after signing in.")
        result = ctypes.windll.user32.MessageBoxW(None, message, "Fulminate administrator setup", 0x1001)
        return result == 1
    except (OSError, AttributeError):
        return False
