"""Whether the screen is ours: no lock screen, Ctrl+Alt+Del or UAC prompt has it.

A secure screen switches the input desktop to one no user process can open, and every game
loses its render device while it is up. ``ClientResizer`` asks this when an apply's byte is
taken back, to tell a device lost to a secure screen from a client that can't resize
(``docs/WINDOW_SIZING.md``, "Through a device loss"). BartleBuddy's ``tools/probe_device_loss.py``
measured it, with the same call.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

_DESKTOP_SWITCHDESKTOP = 0x0100

if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _user32.OpenInputDesktop.restype = wintypes.HANDLE
    _user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    _user32.CloseDesktop.restype = wintypes.BOOL
else:  # pragma: no cover - the apps run on Windows only
    _user32 = None


def is_ours() -> bool:
    """False while a secure screen has the input desktop; True off Windows, where there is none."""
    if _user32 is None:  # pragma: no cover
        return True
    handle = _user32.OpenInputDesktop(0, False, _DESKTOP_SWITCHDESKTOP)
    if not handle:
        return False
    _user32.CloseDesktop(handle)
    return True
