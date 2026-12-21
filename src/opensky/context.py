"""What the user is looking at when they summon OpenSky: active window and selected text."""

from __future__ import annotations

import os
import sys
import time


def active_window_title() -> str | None:
    try:
        import pygetwindow as gw  # ships with pyautogui on Windows

        w = gw.getActiveWindow()
        return (w.title or None) if w else None
    except Exception:
        return None


def foreground_handle() -> int | None:
    if sys.platform != "win32":
        return None
    import ctypes

    return ctypes.windll.user32.GetForegroundWindow() or None


def opensky_in_front() -> bool:
    """True when one of OpenSky's own windows, such as the bar showing an answer, has the keyboard.

    The desktop shell passes its process id in OPENSKY_SHELL_PID; its windows belong to that process.
    """
    shell, handle = os.environ.get("OPENSKY_SHELL_PID"), foreground_handle()
    if not shell or not handle:
        return False
    import ctypes

    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    return str(pid.value) == shell


def focus_handle(handle: int | None) -> None:
    """Give keyboard focus back to the app the user was working in."""
    if sys.platform != "win32" or not handle:
        return
    import ctypes

    ctypes.windll.user32.SetForegroundWindow(handle)


def is_fullscreen_app() -> bool:
    """True when another application is running fullscreen (game, video, presentation) on Windows."""
    if sys.platform != "win32" or opensky_in_front():
        return False
    try:
        import ctypes
        from ctypes import wintypes

        # 1. Windows shell notification state catches Direct3D fullscreen & presentation mode.
        state = ctypes.c_int(0)
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0:
            # QUNS_BUSY=2, QUNS_RUNNING_D3D_FULL_SCREEN=3, QUNS_PRESENTATION_MODE=4
            if state.value in (2, 3, 4):
                return True

        # 2. Check if the foreground window covers its entire monitor (borderless fullscreen / browser video).
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False
        cls_buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls_buf, 64)
        if cls_buf.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return False
        win_rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(win_rect)):
            return False

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        monitor = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        if not monitor:
            return False
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return False
        m = info.rcMonitor
        return (
            win_rect.left <= m.left
            and win_rect.top <= m.top
            and win_rect.right >= m.right
            and win_rect.bottom >= m.bottom
            and (win_rect.right - win_rect.left) >= (m.right - m.left)
            and (win_rect.bottom - win_rect.top) >= (m.bottom - m.top)
        )
    except Exception:
        return False


def grab_selection() -> str | None:
    """Copy the current selection without losing the user's clipboard."""
    try:
        import pyautogui
        import pyperclip
    except Exception:
        return None
    try:
        old = pyperclip.paste()
    except Exception:
        old = None
    sentinel = f"__opensky_{time.time_ns()}__"
    try:
        pyperclip.copy(sentinel)
        pyautogui.keyUp("alt")
        pyautogui.keyUp("shift")
        pyautogui.hotkey("command" if sys.platform == "darwin" else "ctrl", "c")
        time.sleep(0.15)
        text = pyperclip.paste()
    except Exception:
        text = sentinel
    finally:
        if old is not None:
            try:
                pyperclip.copy(old)
            except Exception:
                pass
    if not text or text == sentinel:
        return None
    return text[:4000]
