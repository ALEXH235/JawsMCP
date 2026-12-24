"""Keyboard input, sent the way a person's keystrokes arrive (SendInput), so JAWS handles them itself."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):  # only here to give the union its real size
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT

# name -> (virtual key, extended)
_NAMED: dict[str, tuple[int, bool]] = {
    "enter": (0x0D, False), "return": (0x0D, False), "tab": (0x09, False),
    "escape": (0x1B, False), "esc": (0x1B, False), "space": (0x20, False), "spacebar": (0x20, False),
    "backspace": (0x08, False), "delete": (0x2E, True), "del": (0x2E, True),
    "insert": (0x2D, True), "ins": (0x2D, True), "jawskey": (0x2D, True), "jaws": (0x2D, True),
    "home": (0x24, True), "end": (0x23, True),
    "pageup": (0x21, True), "pgup": (0x21, True), "pagedown": (0x22, True), "pgdn": (0x22, True),
    "left": (0x25, True), "up": (0x26, True), "right": (0x27, True), "down": (0x28, True),
    "leftarrow": (0x25, True), "uparrow": (0x26, True), "rightarrow": (0x27, True), "downarrow": (0x28, True),
    "ctrl": (0x11, False), "control": (0x11, False), "alt": (0x12, False), "shift": (0x10, False),
    "win": (0x5B, True), "windows": (0x5B, True),
    "capslock": (0x14, False), "apps": (0x5D, True), "menu": (0x5D, True), "applications": (0x5D, True),
    "printscreen": (0x2C, True), "pause": (0x13, False),
    "numpadplus": (0x6B, False), "numpadminus": (0x6D, False), "numpadstar": (0x6A, False),
    "numpadslash": (0x6F, True), "numpadenter": (0x0D, True), "numpaddot": (0x6E, False),
    "plus": (0xBB, False), "minus": (0xBD, False), "comma": (0xBC, False), "period": (0xBE, False),
}
_NAMED.update({f"f{n}": (0x6F + n, False) for n in range(1, 25)})
_NAMED.update({f"numpad{n}": (0x60 + n, False) for n in range(10)})


def parse_chord(chord: str) -> list[tuple[int, bool]]:
    """'ctrl+shift+a' -> the keys to hold down, in order. Raises ValueError for an unknown key."""
    text = chord.strip()
    if not text:
        raise ValueError("Empty key.")
    parts = ["+"] if text == "+" else [p.strip() for p in text.replace("++", "+plus").split("+")]
    keys: list[tuple[int, bool]] = []
    for part in parts:
        name = part.lower()
        if name in _NAMED:
            keys.append(_NAMED[name])
        elif len(part) == 1:
            scan = user32.VkKeyScanW(ord(part))
            if scan == -1 or (scan & 0xFF) == 0xFF:
                raise ValueError(f"The character {part!r} is not on the current keyboard layout.")
            if scan & 0x100 and (0x10, False) not in keys:
                keys.append((0x10, False))
            keys.append((scan & 0xFF, False))
        else:
            raise ValueError(
                f"Unknown key {part!r} in {chord!r}. Use names such as tab, enter, escape, space, insert, "
                "up, down, home, f6, ctrl, alt, shift, win, numpad5, or a single character."
            )
    return keys


_JAWS_NAMES = {
    "enter": "Enter", "return": "Enter", "tab": "Tab", "escape": "Escape", "esc": "Escape",
    "space": "Space", "spacebar": "Space", "backspace": "Backspace", "delete": "Delete", "del": "Delete",
    "insert": "Insert", "ins": "Insert", "jawskey": "Insert", "jaws": "Insert", "home": "Home", "end": "End",
    "pageup": "PageUp", "pgup": "PageUp", "pagedown": "PageDown", "pgdn": "PageDown",
    "left": "LeftArrow", "up": "UpArrow", "right": "RightArrow", "down": "DownArrow",
    "leftarrow": "LeftArrow", "uparrow": "UpArrow", "rightarrow": "RightArrow", "downarrow": "DownArrow",
    "ctrl": "Control", "control": "Control", "alt": "Alt", "shift": "Shift", "win": "Windows", "windows": "Windows",
    "apps": "Applications", "menu": "Applications", "applications": "Applications",
}


def jaws_key_name(chord: str) -> str:
    """The chord in the spelling JAWS's TypeKey function takes: 'shift+tab' -> 'Shift+Tab'."""
    parse_chord(chord)  # same validation as for real input
    text = chord.strip()
    parts = ["+"] if text == "+" else [p.strip() for p in text.replace("++", "+plus").split("+")]
    return "+".join(_JAWS_NAMES.get(p.lower(), p.upper() if p.lower().startswith(("f", "numpad")) and len(p) > 1 else p) for p in parts)


def foreground_exe() -> str:
    """Full path of the program whose window is in front, or '' if it cannot be read."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    user32.GetForegroundWindow.restype = wintypes.HWND
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        ok = kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, buf, ctypes.byref(size))
        return buf.value if ok else ""
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


def foreground_is_jaws() -> bool:
    """JAWS's own windows run at a level that Windows does not let ordinary programs send input to."""
    return "\\freedom scientific\\" in foreground_exe().lower()


def _send(vk: int, extended: bool, up: bool) -> None:
    flags = (KEYEVENTF_EXTENDEDKEY if extended else 0) | (KEYEVENTF_KEYUP if up else 0)
    scan = user32.MapVirtualKeyW(vk, 0)
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags)
    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
        raise OSError(ctypes.get_last_error(), "Windows blocked the keyboard input (is a secure or elevated window in front?).")


# shift, ctrl, alt (generic, left, right) and the Windows keys: (virtual key, extended)
_MODIFIERS = [
    (0xA0, False), (0xA1, False), (0xA2, False), (0xA3, True), (0xA4, False), (0xA5, True),
    (0x10, False), (0x11, False), (0x12, False), (0x5B, True), (0x5C, True),
]


def release_stuck_modifiers() -> list[int]:
    """Lets go of any modifier key that Windows thinks is held down. Returns the ones released.

    JAWS can leave one down: when a command that was started with a modifier (ctrl+f opens
    JAWS Find) later types a key of its own, JAWS puts the modifier back as it was when the
    command began, although the key was let go long before. Everything typed after that
    would arrive as a ctrl combination. Nobody is holding keys during an automated run, so
    a modifier that is down here is one of those.
    """
    user32.GetAsyncKeyState.restype = ctypes.c_short
    released = []
    for vk, extended in _MODIFIERS:
        if user32.GetAsyncKeyState(vk) & 0x8000:
            _send(vk, extended, up=True)
            released.append(vk)
    if released:
        time.sleep(0.03)
    return released


def press(chord: str, hold: float = 0.02) -> None:
    keys = parse_chord(chord)
    release_stuck_modifiers()
    for vk, ext in keys:
        _send(vk, ext, up=False)
        time.sleep(hold)
    for vk, ext in reversed(keys):
        _send(vk, ext, up=True)
        time.sleep(hold)


def type_text(text: str, delay: float = 0.01) -> None:
    release_stuck_modifiers()
    for ch in text.replace("\r\n", "\n"):
        if ch == "\n":
            press("enter")
        elif ch == "\t":
            press("tab")
        else:
            data = ch.encode("utf-16-le")
            for i in range(0, len(data), 2):
                unit = int.from_bytes(data[i : i + 2], "little")
                for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
                    inp = INPUT(type=INPUT_KEYBOARD)
                    inp.u.ki = KEYBDINPUT(wVk=0, wScan=unit, dwFlags=flags)
                    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
                        raise OSError(ctypes.get_last_error(), "Windows blocked the keyboard input.")
        time.sleep(delay)
