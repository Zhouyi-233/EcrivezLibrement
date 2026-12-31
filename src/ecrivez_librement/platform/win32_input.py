"""Windows Win32 helpers: non-activating overlay & IME-independent text injection."""

from __future__ import annotations

import ctypes
import os
import sys
import time
import uuid
from ctypes import wintypes
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

# Window styles
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000

# ShowWindow commands
SW_SHOWNOACTIVATE = 4
SW_SHOWMINNOACTIVE = 7

# Window messages
WM_ACTIVATE = 0x0006
WM_MOUSEACTIVATE = 0x0021
WM_CHAR = 0x0102
WM_SYSCHAR = 0x0106
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001
MA_NOACTIVATE = 3
WM_HOTKEY = 0x0312
GA_ROOT = 2

# Hotkey modifiers
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

# SendInput constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

# UI Automation ControlType IDs
UIA_BUTTON_CONTROL_TYPE = 50000
UIA_CHECKBOX_CONTROL_TYPE = 50002
UIA_EDIT_CONTROL_TYPE = 50004
UIA_HYPERLINK_CONTROL_TYPE = 50005
UIA_LISTITEM_CONTROL_TYPE = 50007
UIA_MENUITEM_CONTROL_TYPE = 50011
UIA_RADIOBUTTON_CONTROL_TYPE = 50013
UIA_TABITEM_CONTROL_TYPE = 50019
UIA_TEXT_CONTROL_TYPE = 50020
UIA_CUSTOM_CONTROL_TYPE = 50025
UIA_GROUP_CONTROL_TYPE = 50026
UIA_DOCUMENT_CONTROL_TYPE = 50030
UIA_PANE_CONTROL_TYPE = 50033
_EDITABLE_UIA_TYPES = {UIA_EDIT_CONTROL_TYPE, UIA_DOCUMENT_CONTROL_TYPE}
_CONTAINER_UIA_TYPES = {
    UIA_TEXT_CONTROL_TYPE,
    UIA_GROUP_CONTROL_TYPE,
    UIA_PANE_CONTROL_TYPE,
    UIA_CUSTOM_CONTROL_TYPE,
    UIA_LISTITEM_CONTROL_TYPE,
}
_BLOCKED_UIA_TYPES = {
    UIA_BUTTON_CONTROL_TYPE,
    UIA_CHECKBOX_CONTROL_TYPE,
    UIA_HYPERLINK_CONTROL_TYPE,
    UIA_MENUITEM_CONTROL_TYPE,
    UIA_RADIOBUTTON_CONTROL_TYPE,
    UIA_TABITEM_CONTROL_TYPE,
}
_EDITABLE_WIN32_CLASSES = ("edit", "richedit", "scintilla", "_wwg", "consolewindowclass")

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_CONTROL = 0x11
VK_SPACE = 0x20
VK_F = 0x46
VK_M = 0x4D
VK_V = 0x56

# Clipboard constants
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

if IS_WINDOWS:
    ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("_union",)
        _fields_ = [
            ("type", wintypes.DWORD),
            ("_union", _INPUT_UNION),
        ]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ole32 = ctypes.OleDLL("ole32")
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_str(cls, text: str) -> "GUID":
            u = uuid.UUID(text)
            return cls(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))

    _CLSID_CUI_AUTOMATION = GUID.from_str("{ff48dba4-60ef-4201-aa87-54103eef594e}")
    _IID_IUI_AUTOMATION = GUID.from_str("{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}")

    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT
    user32.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)
    user32.SetCursorPos.restype = wintypes.BOOL
    user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.WindowFromPoint.argtypes = (wintypes.POINT,)
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.ScreenToClient.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
    user32.ScreenToClient.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.PostMessageW.restype = wintypes.BOOL
    user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetParent.argtypes = (wintypes.HWND,)
    user32.GetParent.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.GetClassNameW.restype = ctypes.c_int

    user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.GetWindowLongW.restype = wintypes.LONG
    user32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.LONG)
    user32.SetWindowLongW.restype = wintypes.LONG
    user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.ShowWindow.restype = wintypes.BOOL
    user32.GetForegroundWindow.argtypes = ()
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.RegisterWindowMessageW.argtypes = (wintypes.LPCWSTR,)
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = (wintypes.LPCWSTR,)
    shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long

    user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.UnregisterHotKey.restype = wintypes.BOOL

    user32.OpenClipboard.argtypes = (wintypes.HWND,)
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = ()
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = ()
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = (wintypes.UINT,)
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
    user32.SetClipboardData.restype = wintypes.HANDLE

    kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    kernel32.GetCurrentThreadId.argtypes = ()
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD


TOGGLE_WINDOW_MESSAGE_NAME = "EcrivezLibrement_ToggleWindow_v1"
APP_USER_MODEL_ID = "EcrivezLibrement.App.1"


def set_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> bool:
    """Bind a dedicated Windows AppUserModelID so the taskbar uses our custom icon instead of pythonw.exe."""
    if not IS_WINDOWS:
        return False
    try:
        return shell32.SetCurrentProcessExplicitAppUserModelID(app_id) == 0
    except Exception:
        return False


def register_toggle_window_message() -> int:
    """Register the shared Win32 message used by EcrivezLibrement.exe to toggle an existing instance."""
    if not IS_WINDOWS:
        return 0
    try:
        return int(user32.RegisterWindowMessageW(TOGGLE_WINDOW_MESSAGE_NAME))
    except Exception:
        return 0


def get_instance_hwnd_path() -> Path:
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else (Path.home() / ".config")
    return base / "EcrivezLibrement" / "instance.hwnd"


def write_instance_hwnd(hwnd: int) -> None:
    if not hwnd:
        return
    try:
        p = get_instance_hwnd_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(int(hwnd)), encoding="utf-8")
    except Exception:
        pass


def clear_instance_hwnd() -> None:
    try:
        p = get_instance_hwnd_path()
        if p.exists():
            p.unlink()
    except Exception:
        pass


def apply_no_activate(hwnd: int) -> bool:
    """Attach WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_APPWINDOW so the canvas stays on taskbar without stealing focus."""
    if not IS_WINDOWS or not hwnd:
        return False
    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    new_style = (ex_style & ~WS_EX_TOOLWINDOW) | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_APPWINDOW
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
    return True


def minimize_no_activate(hwnd: int) -> bool:
    """Minimize window to the taskbar without stealing focus from the active app."""
    if not IS_WINDOWS or not hwnd:
        return False
    return bool(user32.ShowWindow(hwnd, SW_SHOWMINNOACTIVE))


def restore_no_activate(hwnd: int) -> bool:
    """Restore a minimized window to its previous position without stealing focus."""
    if not IS_WINDOWS or not hwnd:
        return False
    return bool(user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE))


def get_foreground_window() -> int:
    if not IS_WINDOWS:
        return 0
    return int(user32.GetForegroundWindow() or 0)


def set_foreground_window(hwnd: int) -> bool:
    if not IS_WINDOWS or not hwnd:
        return False
    return bool(user32.SetForegroundWindow(wintypes.HWND(int(hwnd))))


def register_global_hotkey(hwnd: int, hotkey_id: int, modifiers: int, vk: int) -> bool:
    if not IS_WINDOWS or not hwnd:
        return False
    return bool(user32.RegisterHotKey(hwnd, hotkey_id, modifiers, vk))


def unregister_global_hotkey(hwnd: int, hotkey_id: int) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    user32.UnregisterHotKey(hwnd, hotkey_id)


def _send_inputs(items: list["INPUT"]) -> bool:
    if not IS_WINDOWS or not items:
        return False
    arr = (INPUT * len(items))(*items)
    sent = user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))
    return sent == len(items)


def _vk_pair(vk: int) -> list["INPUT"]:
    return [
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0)),
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP)),
    ]


def _unicode_code_unit_pair(code_unit: int) -> list["INPUT"]:
    return [
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE)),
        INPUT(
            type=INPUT_KEYBOARD,
            ki=KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
        ),
    ]


def send_backspaces(count: int) -> bool:
    """Send `count` Backspace key presses to undo a recent commit."""
    if not IS_WINDOWS or count <= 0:
        return False
    events: list[INPUT] = []
    for _ in range(count):
        events.extend(_vk_pair(VK_BACK))
    return _send_inputs(events)


def inject_via_unicode(text: str) -> bool:
    """Inject arbitrary Unicode text directly via SendInput (bypasses active IME)."""
    if not IS_WINDOWS or not text:
        return False
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    events: list[INPUT] = []
    for ch in normalized:
        if ch == "\n":
            events.extend(_vk_pair(VK_RETURN))
        elif ch == "\t":
            events.extend(_vk_pair(VK_TAB))
        elif ord(ch) < 32:
            # Strip stray non-printable control chars that cause Win32 Edit controls to beep
            continue
        else:
            raw = ch.encode("utf-16-le")
            for idx in range(0, len(raw), 2):
                code_unit = int.from_bytes(raw[idx : idx + 2], "little")
                events.extend(_unicode_code_unit_pair(code_unit))
    return _send_inputs(events)


def _open_clipboard_retry(retries: int = 8, delay: float = 0.015) -> bool:
    for _ in range(retries):
        if user32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def _get_clipboard_text() -> str | None:
    if not IS_WINDOWS or not _open_clipboard_retry():
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _set_clipboard_text(text: str) -> bool:
    if not IS_WINDOWS or not _open_clipboard_retry():
        return False
    try:
        user32.EmptyClipboard()
        encoded = (text + "\x00").encode("utf-16-le")
        hglobal = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hglobal:
            return False
        ptr = kernel32.GlobalLock(hglobal)
        if not ptr:
            kernel32.GlobalFree(hglobal)
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(hglobal)
        if not user32.SetClipboardData(CF_UNICODETEXT, hglobal):
            kernel32.GlobalFree(hglobal)
            return False
        return True
    finally:
        user32.CloseClipboard()


def copy_text_to_clipboard(text: str) -> bool:
    """Copy plain Unicode text into the Windows clipboard without sending keystrokes."""
    if not IS_WINDOWS or not text:
        return False
    return _set_clipboard_text(text)


def inject_via_clipboard(text: str, restore_delay: float = 0.14) -> bool:
    """Fallback injection: backup clipboard -> Ctrl+V -> restore previous text."""
    if not IS_WINDOWS or not text:
        return False
    previous = _get_clipboard_text()
    if not _set_clipboard_text(text):
        return False
    events = [
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_CONTROL, wScan=0, dwFlags=0)),
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_V, wScan=0, dwFlags=0)),
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_V, wScan=0, dwFlags=KEYEVENTF_KEYUP)),
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_CONTROL, wScan=0, dwFlags=KEYEVENTF_KEYUP)),
    ]
    ok = _send_inputs(events)
    if previous is not None:
        time.sleep(restore_delay)
        _set_clipboard_text(previous)
    return ok


def _release_com(obj: ctypes.c_void_p) -> None:
    if obj.value:
        try:
            vt = ctypes.cast(
                ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p)).contents,
                ctypes.POINTER(ctypes.c_void_p),
            )
            release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])
            release(obj)
        except Exception:
            pass
        obj.value = None


def _get_uia_control_type(elem: ctypes.c_void_p) -> int:
    ev = ctypes.cast(
        ctypes.cast(elem, ctypes.POINTER(ctypes.c_void_p)).contents,
        ctypes.POINTER(ctypes.c_void_p),
    )
    get_ct = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)
    )(ev[21])
    ct = ctypes.c_int(0)
    if get_ct(elem, ctypes.byref(ct)) == 0:
        return int(ct.value)
    return 0


def _get_uia_process_id(elem: ctypes.c_void_p) -> int:
    ev = ctypes.cast(
        ctypes.cast(elem, ctypes.POINTER(ctypes.c_void_p)).contents,
        ctypes.POINTER(ctypes.c_void_p),
    )
    get_pid = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)
    )(ev[20])
    pid = ctypes.c_int(0)
    if get_pid(elem, ctypes.byref(pid)) == 0:
        return int(pid.value)
    return 0


def _win32_class_is_editable(x: int, y: int) -> bool:
    try:
        hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        if hwnd:
            buf = ctypes.create_unicode_buffer(128)
            if user32.GetClassNameW(hwnd, buf, 128) > 0:
                cname = buf.value.lower()
                if any(token in cname for token in _EDITABLE_WIN32_CLASSES):
                    return True
    except Exception:
        pass
    return False


def find_editable_control_point(
    points: list[tuple[int, int]],
) -> tuple[tuple[int, int] | None, int]:
    """Probe prioritized physical screen points inside a single UIA session.

    Returns ((x, y), control_type) for the first point hitting an Edit/Document control
    (or a Text run directly inside an Edit control), while strictly rejecting buttons,
    hyperlinks, menus, tabs, checkboxes, and radio buttons.
    """
    if not IS_WINDOWS or not points:
        return None, 0

    try:
        ole32.CoInitialize(None)
    except OSError:
        pass

    uia = ctypes.c_void_p()
    walker = ctypes.c_void_p()
    try:
        hr = ole32.CoCreateInstance(
            ctypes.byref(_CLSID_CUI_AUTOMATION),
            None,
            1,  # CLSCTX_INPROC_SERVER
            ctypes.byref(_IID_IUI_AUTOMATION),
            ctypes.byref(uia),
        )
        if hr == 0 and uia.value:
            vt = ctypes.cast(
                ctypes.cast(uia, ctypes.POINTER(ctypes.c_void_p)).contents,
                ctypes.POINTER(ctypes.c_void_p),
            )
            elem_from_pt = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wintypes.POINT, ctypes.POINTER(ctypes.c_void_p)
            )(vt[7])
            get_walker = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
            )(vt[14])
            get_parent = None
            if get_walker(uia, ctypes.byref(walker)) == 0 and walker.value:
                wvt = ctypes.cast(
                    ctypes.cast(walker, ctypes.POINTER(ctypes.c_void_p)).contents,
                    ctypes.POINTER(ctypes.c_void_p),
                )
                get_parent = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
                )(wvt[3])

            self_pid = os.getpid()
            for px, py in points:
                elem = ctypes.c_void_p()
                try:
                    if elem_from_pt(uia, wintypes.POINT(int(px), int(py)), ctypes.byref(elem)) == 0 and elem.value:
                        if _get_uia_process_id(elem) == self_pid:
                            continue
                        ct = _get_uia_control_type(elem)
                        if ct in _EDITABLE_UIA_TYPES:
                            return (int(px), int(py)), ct
                        if ct in _BLOCKED_UIA_TYPES:
                            continue
                        # Existing text / line-container nodes inside Chromium/Electron/Obsidian
                        # editors (e.g. Text -> Group -> Edit) can sit several levels beneath Edit.
                        if ct in _CONTAINER_UIA_TYPES and get_parent is not None:
                            cur = elem
                            elem = ctypes.c_void_p()  # ownership moved to cur
                            try:
                                for _ in range(6):
                                    parent = ctypes.c_void_p()
                                    if get_parent(walker, cur, ctypes.byref(parent)) != 0 or not parent.value:
                                        break
                                    _release_com(cur)
                                    cur = parent
                                    pct = _get_uia_control_type(cur)
                                    if pct == UIA_EDIT_CONTROL_TYPE:
                                        return (int(px), int(py)), pct
                                    if pct in _BLOCKED_UIA_TYPES:
                                        break
                            finally:
                                _release_com(cur)
                finally:
                    _release_com(elem)
    except Exception:
        pass
    finally:
        _release_com(walker)
        _release_com(uia)

    # Fallback: classic Win32 class name check
    for px, py in points:
        if _win32_class_is_editable(px, py):
            return (int(px), int(py)), UIA_EDIT_CONTROL_TYPE
    return None, 0


def is_editable_control_at(x: int, y: int) -> tuple[bool, int]:
    """Safely check via Windows UI Automation whether physical screen point (x, y) is editable."""
    pt, ct = find_editable_control_point([(int(x), int(y))])
    return (pt is not None), ct


def _physical_to_virtual_desktop_abs(
    x: int,
    y: int,
    vx: int,
    vy: int,
    vw: int,
    vh: int,
) -> tuple[int, int]:
    """Map physical screen pixel (x, y) to Win32 SendInput VIRTUALDESK [0..65535] coordinates."""
    dx = int(round((int(x) - int(vx)) * 65535.0 / max(1, int(vw) - 1)))
    dy = int(round((int(y) - int(vy)) * 65535.0 / max(1, int(vh) - 1)))
    return max(0, min(65535, dx)), max(0, min(65535, dy))


def _make_lparam(x: int, y: int) -> int:
    """Pack signed 16-bit client coordinates (x, y) into a Win32 LPARAM."""
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def _activate_window_no_mouse(root_hwnd: int) -> bool:
    """Bring `root_hwnd` to foreground without moving or clicking the hardware cursor."""
    if not IS_WINDOWS or not root_hwnd:
        return False
    fg = int(user32.GetForegroundWindow() or 0)
    if fg == root_hwnd:
        return True
    if user32.SetForegroundWindow(wintypes.HWND(root_hwnd)):
        if int(user32.GetForegroundWindow() or 0) == root_hwnd:
            return True
    cur_tid = int(kernel32.GetCurrentThreadId())
    fg_tid = int(user32.GetWindowThreadProcessId(wintypes.HWND(fg), None)) if fg else 0
    attached = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        user32.SetForegroundWindow(wintypes.HWND(root_hwnd))
    finally:
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    return int(user32.GetForegroundWindow() or 0) == root_hwnd


def click_at(x: int, y: int) -> bool:
    """Click physical screen coordinates (x, y) reliably even while a stylus hovers over a tablet.

    Primary path: send WM_MOUSEMOVE/WM_LBUTTONDOWN/WM_LBUTTONUP via PostMessageW directly to the
    target window in client coordinates. Because this bypasses the global hardware mouse pointer,
    a hovering stylus (133-266Hz HID pointer hijack) can never steal or drag the click away.

    Fallback path: if the target HWND cannot be messaged or activated directly, fall back to an
    atomic 0ms SetCursorPos + SendInput([LEFTDOWN, LEFTUP]).
    """
    if not IS_WINDOWS:
        return False
    px, py = int(x), int(y)
    hwnd = int(user32.WindowFromPoint(wintypes.POINT(px, py)) or 0)
    if hwnd:
        buf = ctypes.create_unicode_buffer(128)
        if (
            user32.GetClassNameW(wintypes.HWND(hwnd), buf, 128) > 0
            and "intermediate d3d" in buf.value.lower()
        ):
            parent = int(user32.GetParent(wintypes.HWND(hwnd)) or 0)
            if parent:
                hwnd = parent
        root_hwnd = int(user32.GetAncestor(wintypes.HWND(hwnd), GA_ROOT) or hwnd)
        if _activate_window_no_mouse(root_hwnd):
            pt = wintypes.POINT(px, py)
            if user32.ScreenToClient(wintypes.HWND(hwnd), ctypes.byref(pt)):
                lparam = _make_lparam(pt.x, pt.y)
                user32.PostMessageW(wintypes.HWND(hwnd), WM_MOUSEMOVE, 0, lparam)
                ok_down = bool(
                    user32.PostMessageW(wintypes.HWND(hwnd), WM_LBUTTONDOWN, MK_LBUTTON, lparam)
                )
                time.sleep(0.015)
                ok_up = bool(user32.PostMessageW(wintypes.HWND(hwnd), WM_LBUTTONUP, 0, lparam))
                if ok_down and ok_up:
                    return True

    # Fallback: atomic single-call SendInput with 0ms gap so hovering pens have minimal hijack window
    if not user32.SetCursorPos(px, py):
        return False
    events = [
        INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTDOWN)),
        INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTUP)),
    ]
    return _send_inputs(events)


def inject_text(text: str, strategy: str = "auto") -> bool:
    """Inject text into the currently focused Windows control."""
    if not text:
        return False
    if strategy == "clipboard":
        return inject_via_clipboard(text)
    if strategy == "unicode":
        return inject_via_unicode(text)
    # "auto": SendInput Unicode for short/medium lines; clipboard for long blocks
    if len(text) > 45 or text.count("\n") >= 2:
        if inject_via_clipboard(text):
            return True
    return inject_via_unicode(text)
