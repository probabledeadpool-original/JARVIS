"""Windows 11 window management via ctypes.windll.user32 and psutil."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import difflib
import logging
import sys
from typing import Any

try:
    import psutil  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - optional dependency
    psutil = None

logger = logging.getLogger(__name__)

# Win32 constants
SW_SHOW = 5
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SW_RESTORE = 9

WM_CLOSE = 0x0010

KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_MENU = 0x12  # ALT
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_D = 0x44
VK_LWIN = 0x5B

_WINDOW_QUERY_ALIASES: dict[str, tuple[str, ...]] = {
    "vscode": ("visual studio code", "code"),
    "vs code": ("visual studio code", "code"),
    "terminal": ("windows terminal", "windowsterminal", "wt"),
    "chrome": ("google chrome", "chrome"),
    "edge": ("microsoft edge", "msedge"),
    "explorer": ("file explorer", "explorer"),
}


def _get_user32() -> Any | None:
    if sys.platform != "win32":
        return None
    windll = getattr(ctypes, "windll", None)
    return getattr(windll, "user32", None) if windll is not None else None


def _get_kernel32() -> Any | None:
    if sys.platform != "win32":
        return None
    windll = getattr(ctypes, "windll", None)
    return getattr(windll, "kernel32", None) if windll is not None else None


def _send_key_combo(*vk_codes: int) -> bool:
    """Press and release a sequence of virtual-key codes via keybd_event."""
    user32 = _get_user32()
    if user32 is None:
        return False
    for vk in vk_codes:
        user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vk_codes):
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
    return True


def _process_name_for_pid(pid: int) -> str:
    if pid <= 0 or psutil is None:
        return ""
    try:
        return psutil.Process(pid).name()
    except Exception:
        return ""


class WindowManager:
    """Manages top-level Windows 11 windows and virtual desktops."""

    def list_windows(self) -> list[dict[str, Any]]:
        """Enumerate visible top-level windows with titles and process metadata."""
        user32 = _get_user32()
        if user32 is None:
            return []

        windows: list[dict[str, Any]] = []
        enum_proc_type = ctypes.WINFUNCTYPE(
            ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM
        )

        def _enum_callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True

            pid = ctypes.wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc_name = _process_name_for_pid(int(pid.value))
            windows.append(
                {
                    "hwnd": int(hwnd),
                    "title": title,
                    "pid": int(pid.value),
                    "process_name": proc_name,
                    "is_minimized": bool(user32.IsIconic(hwnd)),
                    "is_maximized": bool(user32.IsZoomed(hwnd)),
                }
            )
            return True

        user32.EnumWindows(enum_proc_type(_enum_callback), 0)
        return windows

    def find_window(self, query: str) -> dict[str, Any] | None:
        """Find the best matching window by title or process name."""
        q = query.strip().lower()
        if not q:
            return None

        windows = self.list_windows()
        if not windows:
            return None

        search_terms = [q, *_WINDOW_QUERY_ALIASES.get(q, ())]

        # 1. Exact process stem or title match
        for term in search_terms:
            for win in windows:
                title_l = win["title"].lower()
                proc_stem = win["process_name"].lower().removesuffix(".exe")
                if term == title_l or (proc_stem and term == proc_stem):
                    return win

        # 2. Substring match on title or process name
        for term in search_terms:
            for win in windows:
                title_l = win["title"].lower()
                proc_stem = win["process_name"].lower().removesuffix(".exe")
                if term in title_l or (proc_stem and term in proc_stem):
                    return win

        # 3. Fuzzy match against titles and process stems
        candidates: dict[str, dict[str, Any]] = {}
        for win in windows:
            candidates[win["title"].lower()] = win
            proc_stem = win["process_name"].lower().removesuffix(".exe")
            if proc_stem:
                candidates.setdefault(proc_stem, win)

        close = difflib.get_close_matches(q, list(candidates.keys()), n=1, cutoff=0.55)
        if close:
            return candidates[close[0]]
        return None

    def _resolve_target_hwnd(
        self, query: str | None, hwnd: int | None = None
    ) -> tuple[int | None, dict[str, Any] | None]:
        user32 = _get_user32()
        if user32 is None:
            return None, None
        if hwnd is not None and int(hwnd) > 0:
            return int(hwnd), None
        if query is None or not query.strip():
            fg = int(user32.GetForegroundWindow())
            return (fg if fg else None), None
        win = self.find_window(query)
        if win is None:
            return None, None
        return int(win["hwnd"]), win

    def focus_window(self, query: str | None = None, hwnd: int | None = None) -> dict[str, Any]:
        """Bring a matching window (or hwnd) to the foreground, restoring it if minimized."""
        user32 = _get_user32()
        kernel32 = _get_kernel32()
        if user32 is None:
            return {"success": False, "message": "Window management requires Windows."}

        win: dict[str, Any] | None = None
        if hwnd is not None and int(hwnd) > 0:
            target_hwnd = int(hwnd)
        else:
            if not query or not query.strip():
                return {"success": False, "message": "No window target specified."}
            win = self.find_window(query)
            if win is None:
                return {"success": False, "message": f"No window matching '{query}' found."}
            target_hwnd = int(win["hwnd"])

        if (win and win.get("is_minimized")) or user32.IsIconic(target_hwnd):
            user32.ShowWindow(target_hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(target_hwnd, SW_SHOW)

        # Windows foreground lock bypass: brief ALT press + AttachThreadInput
        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        target_tid = user32.GetWindowThreadProcessId(target_hwnd, None)
        current_tid = kernel32.GetCurrentThreadId() if kernel32 is not None else 0

        _send_key_combo(VK_MENU)
        attached_fg = False
        attached_target = False
        try:
            if fg_tid and current_tid and fg_tid != current_tid:
                attached_fg = bool(user32.AttachThreadInput(current_tid, fg_tid, True))
            if target_tid and current_tid and target_tid != current_tid:
                attached_target = bool(user32.AttachThreadInput(current_tid, target_tid, True))
            user32.BringWindowToTop(target_hwnd)
            user32.SetForegroundWindow(target_hwnd)
        finally:
            if attached_target:
                user32.AttachThreadInput(current_tid, target_tid, False)
            if attached_fg:
                user32.AttachThreadInput(current_tid, fg_tid, False)

        label = f"'{win['title']}'" if win else f"hwnd {target_hwnd}"
        return {
            "success": True,
            "message": f"Focused {label}.",
            "hwnd": target_hwnd,
            "window": win,
        }

    def minimize_window(self, query: str | None = None, hwnd: int | None = None) -> dict[str, Any]:
        """Minimize a matching window or the current foreground window."""
        user32 = _get_user32()
        if user32 is None:
            return {"success": False, "message": "Window management requires Windows."}
        target_hwnd, win = self._resolve_target_hwnd(query, hwnd=hwnd)
        if not target_hwnd:
            return {"success": False, "message": f"No window matching '{query}' found."}
        user32.ShowWindow(target_hwnd, SW_MINIMIZE)
        label = win["title"] if win else "active window"
        return {"success": True, "message": f"Minimized {label}.", "hwnd": target_hwnd}

    def maximize_window(self, query: str | None = None, hwnd: int | None = None) -> dict[str, Any]:
        """Maximize a matching window or the current foreground window."""
        user32 = _get_user32()
        if user32 is None:
            return {"success": False, "message": "Window management requires Windows."}
        target_hwnd, win = self._resolve_target_hwnd(query, hwnd=hwnd)
        if not target_hwnd:
            return {"success": False, "message": f"No window matching '{query}' found."}
        user32.ShowWindow(target_hwnd, SW_MAXIMIZE)
        label = win["title"] if win else "active window"
        return {"success": True, "message": f"Maximized {label}.", "hwnd": target_hwnd}

    def close_window(self, query: str | None = None, hwnd: int | None = None) -> dict[str, Any]:
        """Send WM_CLOSE to a matching window or the current foreground window."""
        user32 = _get_user32()
        if user32 is None:
            return {"success": False, "message": "Window management requires Windows."}
        target_hwnd, win = self._resolve_target_hwnd(query, hwnd=hwnd)
        if not target_hwnd:
            return {"success": False, "message": f"No window matching '{query}' found."}
        user32.PostMessageW(target_hwnd, WM_CLOSE, 0, 0)
        label = win["title"] if win else "active window"
        return {"success": True, "message": f"Closed {label}.", "hwnd": target_hwnd}

    def snap_window(
        self, query_or_hwnd: str | int | None = None, side: str = "left"
    ) -> dict[str, Any]:
        """Focus a window (if specified) and snap it left or right via Win+Left / Win+Right."""
        side_norm = side.strip().lower()
        if side_norm not in ("left", "right"):
            return {"success": False, "message": f"Invalid snap side '{side}'. Use 'left' or 'right'."}

        if isinstance(query_or_hwnd, int):
            focus_res = self.focus_window(hwnd=query_or_hwnd)
            if not focus_res.get("success"):
                return focus_res
        elif isinstance(query_or_hwnd, str) and query_or_hwnd.strip():
            focus_res = self.focus_window(query=query_or_hwnd)
            if not focus_res.get("success"):
                return focus_res

        vk_dir = VK_LEFT if side_norm == "left" else VK_RIGHT
        if not _send_key_combo(VK_LWIN, vk_dir):
            return {"success": False, "message": "Window snapping requires Windows."}
        return {"success": True, "message": f"Snapped window {side_norm}.", "side": side_norm}

    def window_action(
        self, action: str, target: str = "", hwnd: int | None = None
    ) -> dict[str, Any]:
        """Unified dispatcher for window management actions."""
        act = action.strip().lower()
        query: str | None = target.strip() or None
        target_or_hwnd: str | int | None = hwnd if hwnd is not None else query

        dispatch: dict[str, Any] = {
            "focus": lambda: self.focus_window(query=query, hwnd=hwnd),
            "minimize": lambda: self.minimize_window(query=query, hwnd=hwnd),
            "maximize": lambda: self.maximize_window(query=query, hwnd=hwnd),
            "close": lambda: self.close_window(query=query, hwnd=hwnd),
            "snap_left": lambda: self.snap_window(target_or_hwnd, side="left"),
            "snap_right": lambda: self.snap_window(target_or_hwnd, side="right"),
            "minimize_all": self.minimize_all,
            "desktop_next": self.virtual_desktop_next,
            "desktop_prev": self.virtual_desktop_prev,
        }
        handler = dispatch.get(act)
        if handler is None:
            return {"success": False, "message": f"Unknown window action: '{action}'."}
        return handler()

    def minimize_all(self) -> dict[str, Any]:
        """Toggle desktop / minimize all windows via Win+D."""
        if not _send_key_combo(VK_LWIN, VK_D):
            return {"success": False, "message": "Window management requires Windows."}
        return {"success": True, "message": "Minimized all windows (Win+D)."}

    def virtual_desktop_next(self) -> dict[str, Any]:
        """Switch to the next Windows 11 virtual desktop (Ctrl+Win+Right)."""
        if not _send_key_combo(VK_CONTROL, VK_LWIN, VK_RIGHT):
            return {"success": False, "message": "Virtual desktop switch requires Windows."}
        return {"success": True, "message": "Switched to next virtual desktop."}

    def virtual_desktop_prev(self) -> dict[str, Any]:
        """Switch to the previous Windows 11 virtual desktop (Ctrl+Win+Left)."""
        if not _send_key_combo(VK_CONTROL, VK_LWIN, VK_LEFT):
            return {"success": False, "message": "Virtual desktop switch requires Windows."}
        return {"success": True, "message": "Switched to previous virtual desktop."}
