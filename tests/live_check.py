"""End-to-end check against a running JAWS, through the MCP protocol over stdio.

    uv run python tests/live_check.py

Open tests/fixture.html in Edge or Chrome first and leave it in front. The script
presses keys in that window, so do not touch the keyboard while it runs (under a minute).
"""

import json
import subprocess
import sys

server = subprocess.Popen(
    [sys.executable, "-m", "jawsmcp.server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
)
next_id = 0
failures = []


def rpc(method, params=None, notify=False):
    global next_id
    msg = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        msg["params"] = params
    if not notify:
        next_id += 1
        msg["id"] = next_id
    server.stdin.write(json.dumps(msg) + "\n")
    server.stdin.flush()
    if notify:
        return None
    while True:
        reply = json.loads(server.stdout.readline())
        if reply.get("id") == next_id:
            return reply


def tool(tool_name, **args):
    reply = rpc("tools/call", {"name": tool_name, "arguments": args})
    result = reply.get("result", reply)
    text = "".join(c.get("text", "") for c in result.get("content", []))
    if result.get("isError"):
        print(f"{tool_name}{args} -> ERROR {text}")
        return {"error": text}
    data = result.get("structuredContent")
    if data is None:
        try:
            data = json.loads(text)
        except ValueError:
            data = text
    print(f"{tool_name}{args} ->\n   {json.dumps(data, ensure_ascii=False)[:900]}")
    return data


def check(label, ok):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        failures.append(label)


def said(result):
    if "steps" in result:
        return " | ".join(s for step in result["steps"] for s in step["spoken"]).lower()
    return " | ".join(result.get("spoken", [])).lower()


try:
    init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "live-check", "version": "0"}})
    rpc("notifications/initialized", notify=True)
    names = sorted(t["name"] for t in rpc("tools/list")["result"]["tools"])
    print("tools:", ", ".join(names))
    check("12 tools listed", len(names) == 12)

    status = tool("jaws_status")
    check("JAWS running, bridge answers, speech history on", status.get("bridge") is True and status.get("speechHistoryEnabled") is True)

    focus = tool("jaws_get_focus")
    if "fixture.html" not in json.dumps(focus) and "JAWS MCP test page" not in json.dumps(focus):
        print("The test page is not in front. Open tests/fixture.html in a browser and run this again.")
        sys.exit(2)

    r = tool("jaws_press_keys", keys=["escape", "ctrl+home", "h", "h"])
    check("h moves by heading", "test page heading" in said(r) and "heading level 2" in said(r))

    r = tool("jaws_press_keys", keys=["insert+t"])
    check("insert+t reads the window title", "jaws mcp test page" in said(r))

    r = tool("jaws_press_keys", keys=["ctrl+home", "f", "enter"], include_focus=True)
    check("f finds the edit field with its label and description", "full name" in said(r) and "as shown on your passport" in said(r))
    check("enter turns on forms mode", r.get("focus", {}).get("formsMode") == 1 and r["focus"].get("name") == "Full name")
    check("focus reports the description", r.get("focus", {}).get("description") == "As shown on your passport")

    tool("jaws_press_keys", keys=["ctrl+a", "delete"], wait_ms=400)  # the field may hold text from an earlier run
    r = tool("jaws_type_text", text="Ada L")
    r = tool("jaws_call_function", name="GetObjectValue")
    check("typed text arrived in the field", r.get("result") == "Ada L")

    r = tool("jaws_press_keys", keys=["tab", "space", "tab"])
    check("checkbox announced and checked", "i agree to the terms" in said(r) and "checked" in said(r))
    check("Save button announced", "save changes" in said(r))

    r = tool("jaws_press_keys", keys=["space"], settle_ms=1200)
    check("live region announced after Save", "changes saved at step" in said(r))

    r = tool("jaws_press_keys", keys=["tab"], include_focus=True)
    check("button with no name is announced without one", "save" not in said(r) and "button" in said(r))

    r = tool("jaws_run_script", name="SayWindowTitle")
    check("run_script speaks", "jaws mcp test page" in said(r))

    r = tool("jaws_press_keys", keys=["escape", "ctrl+home"])
    r = tool("jaws_call_function", name="GetHeadingCount", args=[0])
    check("GetHeadingCount(0) is 3", r.get("result") == 3)

    r = tool("jaws_press_keys", keys=["ctrl+f"], include_focus=True)
    in_find = r.get("focus", {}).get("windowTitle") == "JAWS Find"
    check("ctrl+f opens JAWS Find", in_find)
    if in_find:
        r = tool("jaws_press_keys", keys=["escape"], include_focus=True)
        check("escape closes the JAWS dialog (sent through TypeKey)", "note" in r and r.get("focus", {}).get("windowTitle") != "JAWS Find")

    r = tool("jaws_wait_for_speech", text="this is never said", timeout_s=1.5)
    check("wait_for_speech times out cleanly", r.get("matched") is False)

    r = tool("jaws_press_keys", keys=["ctrl+banana"])
    check("unknown key is refused with an explanation", "Unknown key" in r.get("error", ""))

    r = tool("jaws_get_speech_history", last=3, contains="changes saved")
    check("history search finds the live region text", r.get("total", 0) >= 1)
finally:
    server.stdin.close()
    server.wait(timeout=10)

print()
print("All checks passed." if not failures else f"{len(failures)} check(s) failed: " + "; ".join(failures))
sys.exit(1 if failures else 0)
