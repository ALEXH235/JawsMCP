"""MCP server for testing accessibility with the JAWS screen reader."""

from __future__ import annotations

import re
import subprocess
import time
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import keys as keyboard
from .bridge import Jaws, JawsError, jaws_running

INSTRUCTIONS = """\
Tools for testing how software works with the JAWS screen reader on this Windows computer.

- Everything JAWS says is recorded. The action tools (jaws_press_keys, jaws_type_text, jaws_run_script)
  return what JAWS said in response, so you can check an announcement right after causing it.
- "Said" means sent to the speech synthesizer. Speech that was cut off by later speech is still listed.
- Keys go to whichever window has focus, exactly as if typed. Check jaws_get_focus first, and bring the
  application under test to the front (for example with alt+tab) before pressing keys.
- In web pages JAWS uses the virtual cursor: letters are navigation commands (h = next heading, b = button,
  f = form field, t = table, r = region) and up/down read by line. In forms mode letters type text.
  jaws_get_focus reports virtualCursor and formsMode.
- The JAWS key is insert. Examples: insert+t (window title), insert+tab (say focused control),
  insert+f6 (heading list), insert+f7 (link list), insert+down (say all), ctrl (stop speech).
- jaws_call_function calls any JAWS script function by name and returns its result, for anything the
  other tools do not cover (GetDocumentXML, GetListOfTags, GetObjectDescription...).
- jaws_say speaks aloud to the person at the computer. Use it sparingly.
"""

mcp = MCPServer("jaws", instructions=INSTRUCTIONS)
jaws = Jaws()


def _spoken(start: int, wait_ms: int, settle_ms: int) -> list[str]:
    return jaws.collect(start, wait=wait_ms / 1000, settle=settle_ms / 1000)


JAWS_WINDOW_NOTE = (
    "A JAWS window had focus. Windows does not let other programs type into those, so the keys were "
    "sent with JAWS's TypeKey function, which gives them to the window without running JAWS commands."
)


def _press(key: str) -> bool:
    """Presses a key. Returns True if it had to go through JAWS because a JAWS window has focus."""
    try:
        if keyboard.foreground_is_jaws():
            jaws.call("TypeKey", [keyboard.jaws_key_name(key)])
            time.sleep(0.25)
            keyboard.release_stuck_modifiers()  # TypeKey can leave ctrl held down; see keys.py
            return True
        keyboard.press(key)
        return False
    except OSError as e:
        raise JawsError(str(e)) from e


@mcp.tool()
def jaws_status() -> dict[str, Any]:
    """Whether JAWS is running and the bridge script answers, plus the JAWS version, whether speech
    history is turned on, and the application that has focus. Start here."""
    if not jaws_running():
        return {"running": False, "hint": "Use jaws_start to start JAWS."}
    try:
        info = jaws.status()
    except JawsError as e:
        return {"running": True, "bridge": False, "problem": str(e)}
    v = info.pop("jfwVersion", 0)
    info.pop("bridge", None)
    result = {"running": True, "bridge": True, "jawsBuild": f"{v // 100000}.{v // 1000 % 100:02d}.{v % 1000}", **info}
    result["speechHistoryEnabled"] = bool(info.get("speechHistoryEnabled"))
    result["speechMuted"] = bool(info.get("speechMuted"))
    if not result["speechHistoryEnabled"]:
        result["problem"] = "Speech history is turned off in JAWS (Settings Center, Speech History), so no speech can be captured."
    return result


@mcp.tool()
def jaws_start(wait_s: int = 60) -> dict[str, Any]:
    """Starts JAWS if it is not running, and waits until the bridge script answers."""
    if not jaws_running():
        from .install import InstallError, Paths

        try:
            jfw = Paths(None, "enu").jfw
        except InstallError as e:
            raise JawsError(str(e)) from e
        subprocess.Popen([str(jfw)], close_fds=True)
    deadline = time.monotonic() + wait_s
    problem = "JAWS did not start in time."
    while time.monotonic() < deadline:
        if jaws_running():
            try:
                jaws.request("status", timeout=1.0)
                return jaws_status()
            except JawsError as e:
                problem = str(e)
        time.sleep(1)
    raise JawsError(problem)


@mcp.tool()
def jaws_get_speech_history(last: int = 30, contains: str = "") -> dict[str, Any]:
    """What JAWS has said, oldest first: the last `last` utterances, optionally only those containing
    `contains` (case ignored). Covers everything since this server started plus what JAWS still held then.
    JAWS itself keeps only its last 500 utterances."""
    jaws.sync()
    entries = jaws.log
    if contains:
        needle = contains.lower()
        entries = [e for e in entries if needle in e.lower()]
    result: dict[str, Any] = {"total": len(entries), "spoken": entries[-max(last, 0) :] if last > 0 else []}
    if jaws.gaps:
        result["note"] = f"Speech may have been missed {jaws.gaps} time(s): more than 500 utterances passed between two readings."
    return result


@mcp.tool()
def jaws_clear_speech_history() -> str:
    """Empties the speech history, in JAWS and in this server. Useful before a test you want a clean record of."""
    jaws.clear_history()
    jaws.log.clear()
    jaws.gaps = 0
    return "Speech history cleared."


@mcp.tool()
def jaws_press_keys(keys: list[str], wait_ms: int = 1500, settle_ms: int = 600, include_focus: bool = False) -> dict[str, Any]:
    """Presses keys one after another, as if typed on the keyboard, and returns what JAWS said after each.

    Each item is one key or a combination joined with +: "tab", "shift+tab", "enter", "down", "h",
    "insert+f6", "ctrl+home", "alt+tab". To repeat a key, list it several times: ["tab", "tab", "tab"].
    After each key the tool waits up to wait_ms for JAWS to start speaking, then until it has been quiet
    for settle_ms. Raise settle_ms for long announcements. include_focus adds jaws_get_focus after the last key.
    """
    if not keys:
        raise JawsError("Give at least one key.")
    try:
        for k in keys:
            keyboard.parse_chord(k)
    except ValueError as e:
        raise JawsError(str(e)) from e
    steps = []
    through_jaws = False
    for k in keys:
        start = jaws.mark()
        through_jaws = _press(k) or through_jaws
        steps.append({"key": k, "spoken": _spoken(start, wait_ms, settle_ms)})
    result: dict[str, Any] = {"steps": steps}
    if through_jaws:
        result["note"] = JAWS_WINDOW_NOTE
    if include_focus:
        result["focus"] = jaws.focus()
    return result


@mcp.tool()
def jaws_type_text(text: str, wait_ms: int = 800, settle_ms: int = 500) -> dict[str, Any]:
    """Types text into the focused control and returns what JAWS said. For an edit field in a web page, be in
    forms mode first (press enter on the field). Line breaks press enter; tabs press tab."""
    start = jaws.mark()
    result: dict[str, Any] = {}
    try:
        if keyboard.foreground_is_jaws():
            for i, line in enumerate(text.replace("\r\n", "\n").split("\n")):
                if i:
                    jaws.call("TypeKey", ["Enter"])
                if line:
                    jaws.call("TypeString", [line])
            result["note"] = JAWS_WINDOW_NOTE
        else:
            keyboard.type_text(text)
    except OSError as e:
        raise JawsError(str(e)) from e
    return {"spoken": _spoken(start, wait_ms, settle_ms), **result}


@mcp.tool()
def jaws_run_script(name: str, wait_ms: int = 1500, settle_ms: int = 600) -> dict[str, Any]:
    """Runs a JAWS script by name, the same thing its keystroke does, and returns what JAWS said.
    Examples: SayWindowTitle, SayLine, SayAll, MoveToNextHeading, SelectAHeading, ScreenSensitiveHelp.
    JAWS gives no sign if the name does not exist; an empty result can mean that."""
    start = jaws.mark()
    jaws.run_script(name)
    return {"spoken": _spoken(start, wait_ms, settle_ms)}


@mcp.tool()
def jaws_call_function(name: str, args: list[str | int] | None = None, wait_ms: int = 300) -> dict[str, Any]:
    """Calls a JAWS script function (built-in or from the loaded scripts) and returns its result.

    Up to 5 arguments, each a string or an integer (use 1 and 0 for true and false). Functions that return
    an object or fill by-reference parameters are not supported. The functions are described in builtin.jsd
    in JAWS's Scripts folder. Examples: GetDocumentXML (the virtual document as XML), GetListOfTags with
    ["H2", "id"], GetObjectDescription, GetHeadingCount with [0], GetLine, GetWindowName.
    The result also includes anything JAWS said while the function ran."""
    start = jaws.mark()
    data = jaws.call(name, args or [])
    kind = {0: "none", 3: "integer", 8: "string", 9: "object"}.get(data.get("resultType"), "other")
    return {"result": data.get("result"), "resultType": kind, "spoken": _spoken(start, wait_ms, 300)}


@mcp.tool()
def jaws_get_focus() -> dict[str, Any]:
    """What JAWS knows about the focused control: name, type, state, value, description, the window and
    application, which cursor is active (virtualCursor, formsMode), the current line and word, and the
    control's ancestors, nearest first. In a web page also the document title and address."""
    return jaws.focus()


@mcp.tool()
def jaws_wait_for_speech(text: str, timeout_s: float = 10, regex: bool = False) -> dict[str, Any]:
    """Waits until JAWS says something containing `text` (case ignored; a regular expression if regex is true),
    looking only at speech from now on. For announcements that arrive on their own: live regions, alerts,
    notifications, a page that finishes loading. Returns whether it came and everything said meanwhile."""
    try:
        pattern = re.compile(text if regex else re.escape(text), re.IGNORECASE)
    except re.error as e:
        raise JawsError(f"Not a valid regular expression: {e}") from e
    start = jaws.mark()
    deadline = time.monotonic() + timeout_s
    while True:
        jaws.sync()
        said = jaws.log[start:]
        match = next((s for s in said if pattern.search(s)), None)
        if match is not None or time.monotonic() >= deadline:
            return {"matched": match is not None, "match": match, "spoken": said}
        time.sleep(0.1)


@mcp.tool()
def jaws_say(text: str, interrupt: bool = False) -> str:
    """Makes JAWS speak text aloud to the person at the computer. interrupt stops current speech first."""
    jaws.say(text, interrupt)
    return "Spoken."


@mcp.tool()
def jaws_stop_speech() -> str:
    """Silences JAWS, like pressing ctrl."""
    jaws.stop_speech()
    return "Stopped."


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
