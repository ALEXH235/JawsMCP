# JAWS MCP

An MCP server for testing accessibility with the JAWS screen reader. An agent can press keys
the way a person would, read back exactly what JAWS said, and inspect what JAWS knows about
the focused control.

Tested with JAWS 2027 and Microsoft Edge.

## Requirements

- Windows
- JAWS, installed and started at least once
- [uv](https://docs.astral.sh/uv/)
- Python 3.14 or later (uv can download it for you)

## Before you use it

This gives an AI agent real control of the computer, so only use it with an agent you trust and
keep approval prompts on for its tools.

- **It can press any key in any window**, the same as someone at the keyboard. It is not limited to
  the application being tested.
- **`jaws_call_function` can call any JAWS script function**, including `Run`, which starts programs.
- **It reads everything JAWS says**, which can include private messages, email and notifications from
  other programs. That text goes to the agent and whatever AI service it uses.
- **The last request and response stay on disk** in `%LOCALAPPDATA%\jawsmcp` until the next one
  replaces them. You can delete that folder when the server is not running.

Close anything private before a test, and use a test account or a separate computer if you can.

## Setup

Run these commands in the folder you downloaded this repository to.

1. Install the bridge script into your JAWS user settings (nothing shared is changed):

   ```
   uv run jawsmcp-install
   ```

   If JAWS is running it reloads its scripts and the installer confirms the bridge answers.
   `--jaws-version 2026` and `--language deu` pick another install; `--uninstall` removes it.

2. Register the server. This folder has a `.mcp.json`, so Claude Code started here finds it.
   To use it from anywhere, put in the full path to this folder:

   ```
   claude mcp add --scope user jaws -- uv run --directory C:\path\to\jawsmcp jawsmcp
   ```

Speech history must be on in JAWS (it is by default). `jaws_status` tells you if it is not.

## Tools

| Tool | What it does |
| --- | --- |
| `jaws_status` | Is JAWS running, does the bridge answer, version, focused application. |
| `jaws_start` | Starts JAWS and waits for the bridge. |
| `jaws_press_keys` | Presses keys in order and returns what JAWS said after each. |
| `jaws_type_text` | Types text into the focused control. |
| `jaws_run_script` | Runs a JAWS script by name (`SayWindowTitle`, `MoveToNextHeading`...). |
| `jaws_call_function` | Calls any JAWS script function and returns its result. |
| `jaws_get_focus` | Name, type, state, value, description, ancestors, cursor and forms mode. |
| `jaws_get_speech_history` | What JAWS has said, with an optional text filter. |
| `jaws_wait_for_speech` | Waits for an announcement (live regions, alerts, page loads). |
| `jaws_clear_speech_history` | Empties the history. |
| `jaws_say`, `jaws_stop_speech` | Speak to, or silence, the person at the computer. |

Keys go to whichever window is in front, so bring the application under test forward first.

## How it works

The `FreedomSci.JawsApi` COM interface can run script functions but returns only true or
false. To get answers back, `jawsmcp.jss` adds one function, `JawsMcpDispatch`. The server
writes a request to `%LOCALAPPDATA%\jawsmcp\request.txt`, calls `RunFunction`, and the script
writes JSON to `response.json` using `Scripting.FileSystemObject`.

The script lives in `%APPDATA%\Freedom Scientific\JAWS\<version>\Settings\<language>`. JAWS's
own `Default.jss` has `use "myExtensions.jsb"`, a slot for user add-ons; the installer puts a
`myExtensions.jss` in your settings folder (a copy of the shared one plus one `use` line),
which JAWS loads instead of the empty shared one.

## Things learned about JAWS (2027) that shaped this

- **Speech history holds the last 500 utterances**, one per line. The server keeps its own
  running log and empties JAWS's history when it reaches 400, so new speech can always be
  told from old. That also clears the history you see with the JAWS speech history command.
- **History is what was sent to the synthesizer, not what was heard.** Speech cut off by
  later speech is still there. Windows notifications from other programs are included.
- **`RunFunction` returns before the function runs** (about 15 ms before). It also returns
  true for a function that does not exist. The server waits for a response with its request id.
- **Keys sent with SendInput are handled by JAWS like typed keys** (`h` moves by heading,
  `insert+t` reads the title). JAWS's `TypeKey` function is not: it hands the key to the
  application and skips JAWS commands.
- **JAWS's own windows (JAWS Find, Settings Center) do not accept SendInput**; Windows blocks
  input from ordinary programs to them. When one is in front the server uses `TypeKey` instead
  and says so in the result.
- **JAWS can leave ctrl held down** after a command started with ctrl (ctrl+f, JAWS Find) is
  finished off with `TypeKey`. The server releases any modifier that is down before each key.

## Tests

```
uv run pytest                       # no JAWS needed
uv run python tests/live_check.py   # needs JAWS, and tests/fixture.html open in front
```

Run the live check with no other screen reader running if you can; two of them handling the
same keys makes results harder to trust.

## License

MIT. See [LICENSE](LICENSE).
