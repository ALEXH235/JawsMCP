; jawsmcp.jss - JAWS side of the JAWS MCP server.
;
; The server cannot get a value back through the FreedomSci.JawsApi COM
; interface (RunFunction only returns true or false), so it works like this:
;   1. the server writes %LOCALAPPDATA%\jawsmcp\request.txt (UTF-16, one item per line:
;      request id, command, then any arguments);
;   2. it calls RunFunction("JawsMcpDispatch"), which returns at once (the function
;      runs a few milliseconds later);
;   3. this script writes the answer as JSON to %LOCALAPPDATA%\jawsmcp\response.json,
;      with the request id in it, and the server waits for that file.
;
; Installed into the user's settings folder and linked in through myExtensions.jss.

include "hjConst.jsh"

const
	JM_BRIDGE_VERSION = 1

String Function JmEsc (string s)
let s = StringReplaceSubstrings(s, "\\", "\\\\")
let s = StringReplaceSubstrings(s, "\"", "\\\"")
return s
EndFunction

String Function JmStr (string sKey, string sValue)
return "\"" + sKey + "\":\"" + JmEsc(sValue) + "\","
EndFunction

String Function JmInt (string sKey, int n)
return "\"" + sKey + "\":" + IntToString(n) + ","
EndFunction

String Function JmVariant (string sKey, variant v)
var int t
let t = GetVariantType(v)
if t == VT_INT then
	return JmInt(sKey, v)
elif t == VT_STRING then
	return JmStr(sKey, v)
elif t == VT_EMPTY then
	return "\"" + sKey + "\":null,"
endif
return JmStr(sKey, "<object>")
EndFunction

; Argument i of a "call" request. Each argument line starts with i (integer) or s (string).
Variant Function JmArg (string sReq, int i)
var string s
let s = StringSegment(sReq, "\n", 3 + i)
if StringLeft(s, 1) == "i" then
	return StringToInt(StringChopLeft(s, 1))
endif
return StringChopLeft(s, 1)
EndFunction

String Function JmCall (string sReq)
var
	string sFn,
	int nArgs,
	variant r
let sFn = StringSegment(sReq, "\n", 3)
let nArgs = StringSegmentCount(sReq, "\n") - 3
if nArgs <= 0 then
	let r = CallFunctionByName(sFn)
elif nArgs == 1 then
	let r = CallFunctionByName(sFn, JmArg(sReq, 1))
elif nArgs == 2 then
	let r = CallFunctionByName(sFn, JmArg(sReq, 1), JmArg(sReq, 2))
elif nArgs == 3 then
	let r = CallFunctionByName(sFn, JmArg(sReq, 1), JmArg(sReq, 2), JmArg(sReq, 3))
elif nArgs == 4 then
	let r = CallFunctionByName(sFn, JmArg(sReq, 1), JmArg(sReq, 2), JmArg(sReq, 3), JmArg(sReq, 4))
else
	let r = CallFunctionByName(sFn, JmArg(sReq, 1), JmArg(sReq, 2), JmArg(sReq, 3), JmArg(sReq, 4), JmArg(sReq, 5))
endif
return JmVariant("result", r) + JmInt("resultType", GetVariantType(r))
EndFunction

String Function JmStatus ()
return JmInt("bridge", JM_BRIDGE_VERSION)
	+ JmInt("jfwVersion", GetJFWVersion())
	+ JmStr("language", GetJFWLang())
	+ JmVariant("speechHistoryEnabled", CallFunctionByName("GetIntOptionUserSetting", "options", "SpeechHistory"))
	+ JmInt("speechMuted", IsSpeechOff())
	+ JmStr("userSettingsDir", GetUserSettingsDirectory())
	+ JmStr("app", GetAppFileName())
	+ JmStr("configuration", GetActiveConfiguration())
EndFunction

String Function JmFocus ()
var
	string s,
	string sAnc,
	handle h,
	int n,
	int i
let h = GetFocus()
let s = JmStr("name", GetObjectName())
	+ JmStr("type", GetObjectType())
	+ JmStr("subtype", GetObjectSubtype())
	+ JmInt("subtypeCode", GetObjectSubTypeCode())
	+ JmInt("role", GetObjectRole())
	+ JmStr("state", GetObjectState())
	+ JmInt("stateCode", GetObjectStateCode())
	+ JmStr("value", GetObjectValue())
	+ JmStr("description", GetObjectDescription())
	+ JmStr("placeholder", GetObjectPlaceholder())
	+ JmStr("roleDescription", GetObjectTypeDescription())
	+ JmStr("automationId", GetObjectAutomationId())
	+ JmStr("className", GetObjectClassName())
	+ JmStr("hotKey", GetHotKey())
	+ JmStr("windowClass", GetWindowClass(h))
	+ JmStr("windowName", GetWindowName(h))
	+ JmStr("windowTitle", GetWindowName(GetTopLevelWindow(h)))
	+ JmStr("app", GetAppFileName())
	+ JmStr("configuration", GetActiveConfiguration())
	+ JmStr("cursor", GetActiveCursorName())
	+ JmInt("virtualCursor", IsVirtualPCCursor())
	+ JmInt("formsMode", IsFormsModeActive())
	+ JmStr("line", GetLine())
	+ JmStr("word", GetWord())
if IsVirtualPCCursor() then
	let s = s + JmStr("documentTitle", GetDocumentTitle())
		+ JmStr("documentPath", GetDocumentPath())
		+ JmInt("headingLevel", GetCurrentHeadingLevel())
endif
; Ancestors of the focused object, nearest first.
let n = GetAncestorCount()
if n > 30 then
	let n = 30
endif
let sAnc = ""
let i = 1
while i <= n
	if i > 1 then
		let sAnc = sAnc + ","
	endif
	let sAnc = sAnc + "{"
		+ JmStr("name", GetObjectName(false, i))
		+ JmStr("type", GetControlTypeName(GetObjectSubTypeCode(0, i)))
		+ JmInt("role", GetObjectRole(i))
		+ JmStr("state", GetObjectState(false, i))
		+ JmInt("level", i) + "\"x\":0}"
	let i = i + 1
endwhile
return s + "\"ancestors\":[" + sAnc + "],"
EndFunction

Void Function JawsMcpDispatch ()
var
	object fso,
	object f,
	string sDir,
	string sReq,
	string sId,
	string sCmd,
	string sOut
let sDir = GetEnvironmentVariable("LOCALAPPDATA") + "\\jawsmcp"
let fso = CreateObjectEx("Scripting.FileSystemObject", false)
let f = fso.OpenTextFile(sDir + "\\request.txt", 1, false, -1)
let sReq = f.ReadAll()
f.Close()
let sId = StringSegment(sReq, "\n", 1)
let sCmd = StringSegment(sReq, "\n", 2)
let sOut = ""
if sCmd == "status" then
	let sOut = JmStatus()
elif sCmd == "history" then
	let sOut = JmStr("text", GetSpeechHistory())
elif sCmd == "clear" then
	ClearSpeechHistory()
elif sCmd == "focus" then
	let sOut = JmFocus()
elif sCmd == "call" then
	let sOut = JmCall(sReq)
else
	let sOut = JmStr("error", "unknown command: " + sCmd)
endif
; RunFunction returns before this function has run, so the server waits for the
; file. Write it under another name and rename it, so it is never read half written.
let f = fso.CreateTextFile(sDir + "\\response.tmp", true, true)
f.Write("{" + sOut + "\"id\":\"" + JmEsc(sId) + "\"}")
f.Close()
if fso.FileExists(sDir + "\\response.json") then
	fso.DeleteFile(sDir + "\\response.json")
endif
fso.MoveFile(sDir + "\\response.tmp", sDir + "\\response.json")
EndFunction
