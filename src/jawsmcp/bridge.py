"""Talks to JAWS.

Commands go through the FreedomSci.JawsApi COM interface. Its methods return only
true or false, so anything that needs an answer goes through the script bridge in
jawsmcp.jss: we write a request file, ask JAWS to run JawsMcpDispatch, and wait for
the script to write a JSON response. RunFunction returns before the script has run
(about 15 ms before, measured on JAWS 2027), hence the wait and the request id.
"""

from __future__ import annotations

import ctypes
import json
import logging
import msvcrt
import os
import re
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError

BRIDGE_VERSION = 1
BRIDGE_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "jawsmcp"
DISPATCH_FUNCTION = "JawsMcpDispatch"

# JAWS keeps the last 500 utterances. We empty its history once it holds this many,
# after copying them into our own log, so that new speech can always be told apart
# from old (at the limit, a repeated line looks the same as no new line).
HISTORY_LIMIT = 500
ROTATE_AT = 400

# The bridge normally answers in about 15 ms. Slower than this means JAWS was busy.
SLOW_ANSWER = 0.25


_MARKUP = re.compile(r"</?VOICE\b[^>]*>|[\x00-\x08\x0b-\x1f]", re.IGNORECASE)


class JawsError(ToolError):
    """A problem the person using the server can act on. As a ToolError, its text reaches the MCP client."""


def jaws_running() -> bool:
    return bool(ctypes.windll.user32.FindWindowW("JFWUI2", None))


def new_lines(before: list[str], after: list[str]) -> tuple[list[str], bool]:
    """What `after` has that `before` did not, given that old lines fall off the front.

    Returns the new lines and whether the two snapshots overlapped. No overlap means
    the history was cleared in between, or more went by than it can hold.
    """
    if not before:
        return list(after), True
    for dropped in range(len(before)):
        kept = before[dropped:]
        if after[: len(kept)] == kept:
            return after[len(kept) :], True
    return list(after), False


class Jaws:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._tls = threading.local()
        self._snapshot: list[str] | None = None
        self.log: list[str] = []  # every utterance seen since the server started
        self.gaps = 0  # times speech may have been missed

    # --- COM -----------------------------------------------------------------

    def _api(self):
        api = getattr(self._tls, "api", None)
        if api is None:
            logging.getLogger("comtypes").setLevel(logging.WARNING)
            import comtypes
            import comtypes.client

            comtypes.CoInitialize()
            try:
                api = comtypes.client.CreateObject("FreedomSci.JawsApi", dynamic=True)
            except OSError as e:
                raise JawsError(
                    "The JAWS COM interface (FreedomSci.JawsApi) is not registered. Is JAWS installed?"
                ) from e
            self._tls.api = api
        return api

    def _require_running(self) -> None:
        if not jaws_running():
            raise JawsError("JAWS is not running. Start it (the jaws_start tool does that) and try again.")

    def say(self, text: str, interrupt: bool = False) -> None:
        self._require_running()
        if not self._api().SayString(text, interrupt):
            raise JawsError("JAWS refused to speak the text.")

    def stop_speech(self) -> None:
        self._require_running()
        self._api().StopSpeech()

    def run_script(self, name: str) -> None:
        self._require_running()
        if not self._api().RunScript(name):
            raise JawsError(f"JAWS did not accept the script {name!r}.")

    def run_function(self, name: str) -> None:
        """Runs a script function that takes no arguments. Returns before it has run."""
        self._require_running()
        if not self._api().RunFunction(name):
            raise JawsError(f"JAWS did not accept the function {name!r}.")

    # --- script bridge -------------------------------------------------------

    @contextmanager
    def _exclusive(self):
        """One request at a time, across threads and across server processes."""
        BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
        with self._lock, open(BRIDGE_DIR / "lock", "a+b") as f:
            f.seek(0)
            deadline = time.monotonic() + 15
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise JawsError("Another JAWS MCP server is holding the bridge.") from None
                    time.sleep(0.02)
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

    def request(self, command: str, *args: str, timeout: float = 5.0) -> dict:
        self._require_running()
        for a in args:
            if "\n" in a or "\r" in a:
                raise JawsError("Arguments sent to JAWS cannot contain line breaks.")
        with self._exclusive():
            rid = secrets.token_hex(6)
            response = BRIDGE_DIR / "response.json"
            response.unlink(missing_ok=True)
            body = "\n".join([rid, command, *args])
            (BRIDGE_DIR / "request.txt").write_bytes(b"\xff\xfe" + body.encode("utf-16-le"))
            self.run_function(DISPATCH_FUNCTION)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    raw = response.read_bytes()
                except OSError:
                    time.sleep(0.004)
                    continue
                try:
                    # JAWS writes the string's terminating NUL as well.
                    data = json.loads(raw.decode("utf-16").rstrip("\x00"), strict=False)
                except ValueError:
                    time.sleep(0.004)
                    continue
                if data.get("id") != rid:
                    time.sleep(0.004)
                    continue
                if "error" in data:
                    raise JawsError(f"The JAWS bridge script reported: {data['error']}")
                del data["id"]
                return data
        raise JawsError(
            "JAWS is running but the bridge script did not answer. Either it is not installed "
            "(run `jawsmcp-install`, then restart JAWS) or JAWS is busy, for example showing one of its own dialogs."
        )

    def status(self) -> dict:
        return self.request("status")

    def focus(self) -> dict:
        data = self.request("focus")
        for a in data.get("ancestors", []):
            a.pop("x", None)
        for key in ("line", "word"):  # these can carry JAWS's speech markup
            data[key] = _MARKUP.sub("", data.get(key, "")).strip()
        return {k: v for k, v in data.items() if v not in ("", [])}

    def call(self, name: str, args: list[str | int | bool] | tuple = ()) -> dict:
        if len(args) > 5:
            raise JawsError("At most 5 arguments can be passed to a JAWS function.")
        encoded = [f"i{int(a)}" if isinstance(a, (bool, int)) else f"s{a}" for a in args]
        return self.request("call", name, *encoded, timeout=15.0)

    # --- speech --------------------------------------------------------------

    def _read_history(self) -> list[str]:
        text = self.request("history").get("text", "")
        return [line for line in (l.strip() for l in text.splitlines()) if line]

    def sync(self) -> list[str]:
        """Reads JAWS's speech history and returns what is new since the last read."""
        with self._lock:
            now = self._read_history()
            if self._snapshot is None:
                added = now  # first read: everything JAWS still remembers
            else:
                added, overlapped = new_lines(self._snapshot, now)
                if not overlapped and len(now) >= HISTORY_LIMIT:
                    self.gaps += 1
            self._snapshot = now
            self.log.extend(added)
            return added

    def _timed_sync(self) -> tuple[list[str], bool]:
        """sync(), plus whether JAWS was slow to answer (it was busy with something else)."""
        t = time.monotonic()
        added = self.sync()
        return added, time.monotonic() - t > SLOW_ANSWER

    def mark(self) -> int:
        """Call before an action. Returns the log position that speech after it starts at.

        Waits for JAWS to answer promptly first. A key sent while JAWS is still catching up
        can overlap the previous key, which JAWS passes on to the application late: escape
        followed by ctrl+home then arrives as ctrl+escape.
        """
        with self._lock:
            for _ in range(25):
                _, slow = self._timed_sync()
                if not slow:
                    break
                time.sleep(0.2)
            if self._snapshot is not None and len(self._snapshot) >= ROTATE_AT:
                self.request("clear")
                self._snapshot = []
            return len(self.log)

    def collect(self, start: int, wait: float = 1.5, settle: float = 0.6, timeout: float = 20.0) -> list[str]:
        """Speech since `start`: waits up to `wait` s for it to begin, then for `settle` s of quiet."""
        began = first = time.monotonic()
        last_change = None
        while True:
            time.sleep(0.06)
            added, slow = self._timed_sync()
            now = time.monotonic()
            if slow and now - first < timeout:
                # JAWS was busy, so the time spent waiting for its answer told us nothing
                # about whether it has handled the key yet. Start the wait again.
                began = now
                if last_change is not None:
                    last_change = now
            if added or (last_change is None and len(self.log) > start):
                last_change = now
            if last_change is None:
                if now - began >= wait:
                    break
            elif now - last_change >= settle:
                break
            if now - first >= timeout:
                break
        return self.log[start:]

    def clear_history(self) -> None:
        with self._lock:
            self.sync()
            self.request("clear")
            self._snapshot = []
