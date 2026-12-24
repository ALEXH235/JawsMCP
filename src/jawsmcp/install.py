"""Installs the bridge script into the user's own JAWS settings folder.

Nothing in the shared scripts is changed. JAWS's Default.jss has `use "myExtensions.jsb"`,
a slot for user add-ons, and a myExtensions.jss in the user's settings folder takes the
place of the shared (empty) one. We put our `use "jawsmcp.jsb"` line in that file.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from importlib import resources
from pathlib import Path

USE_LINE = 'use "jawsmcp.jsb" ; JAWS MCP bridge (added by jawsmcp-install)'
USE_RE = re.compile(r'^[ \t]*use[ \t]+"jawsmcp\.jsb".*\r?\n?', re.IGNORECASE | re.MULTILINE)


class InstallError(RuntimeError):
    pass


def _env(name: str) -> Path:
    value = os.environ.get(name)
    if not value:
        raise InstallError(f"The {name} environment variable is not set.")
    return Path(value)


def find_versions() -> list[str]:
    root = _env("ProgramFiles") / "Freedom Scientific" / "JAWS"
    if not root.is_dir():
        return []
    return sorted(d.name for d in root.iterdir() if (d / "scompile.exe").is_file())


class Paths:
    def __init__(self, version: str | None, language: str) -> None:
        versions = find_versions()
        if not versions:
            raise InstallError("JAWS does not appear to be installed (no scompile.exe under Program Files\\Freedom Scientific\\JAWS).")
        if version is None:
            version = versions[-1]
        elif version not in versions:
            raise InstallError(f"JAWS {version} is not installed. Found: {', '.join(versions)}.")
        self.version = version
        self.scompile = _env("ProgramFiles") / "Freedom Scientific" / "JAWS" / version / "scompile.exe"
        self.jfw = self.scompile.with_name("jfw.exe")
        self.user = _env("APPDATA") / "Freedom Scientific" / "JAWS" / version / "Settings" / language
        shared = _env("ProgramData") / "Freedom Scientific" / "JAWS" / version / "Scripts"
        self.shared_extensions = next(
            (p for p in (shared / language / "myExtensions.jss", shared / "myExtensions.jss") if p.is_file()), None
        )


def compile_script(paths: Paths, source: Path) -> None:
    binary = source.with_suffix(".jsb")
    before = binary.stat().st_mtime_ns if binary.exists() else None
    result = subprocess.run([str(paths.scompile), str(source)], capture_output=True, text=True, errors="replace")
    output = (result.stdout + result.stderr).strip()
    after = binary.stat().st_mtime_ns if binary.exists() else None
    if result.returncode != 0 or after is None or after == before or "error" in output.lower():
        raise InstallError(f"JAWS could not compile {source.name}:\n{output or '(no output from scompile)'}")


def _add_use_line(text: str) -> str:
    if USE_RE.search(text):
        return text
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    # After the last include, so constants are known; otherwise at the top.
    at = max((i + 1 for i, line in enumerate(lines) if line.strip().lower().startswith("include ")), default=0)
    if at and not lines[at - 1].endswith(("\n", "\r")):
        lines[at - 1] += newline
    lines.insert(at, USE_LINE + newline)
    return "".join(lines)


def reload_jaws() -> bool:
    """Asks a running JAWS to load the new scripts. True if the bridge then answers."""
    from .bridge import Jaws, JawsError, jaws_running

    if not jaws_running():
        return False
    jaws = Jaws()
    jaws.run_function("ReloadAllConfigs")
    for _ in range(20):
        time.sleep(0.5)
        try:
            jaws.request("status", timeout=1.0)
            return True
        except JawsError:
            continue
    return False


def install(paths: Paths) -> list[str]:
    done = []
    if not paths.user.is_dir():
        raise InstallError(f"Your JAWS settings folder does not exist yet: {paths.user}\nStart JAWS {paths.version} once, then run this again.")
    script = paths.user / "jawsmcp.jss"
    script.write_bytes(resources.files("jawsmcp").joinpath("jawsmcp.jss").read_bytes())
    compile_script(paths, script)
    done.append(f"Compiled {script}")

    extensions = paths.user / "myExtensions.jss"
    if extensions.exists():
        text = extensions.read_text(encoding="utf-8-sig", errors="surrogateescape")
        note = "Added the bridge to your existing"
    elif paths.shared_extensions is not None:
        text = paths.shared_extensions.read_text(encoding="utf-8-sig", errors="surrogateescape")
        note = "Created"
    else:
        text = ""
        note = "Created"
    updated = _add_use_line(text)
    if updated != text or not extensions.exists():
        extensions.write_text(updated, encoding="utf-8", errors="surrogateescape", newline="")
        done.append(f"{note} {extensions}")
    compile_script(paths, extensions)
    done.append(f"Compiled {extensions}")
    return done


def uninstall(paths: Paths) -> list[str]:
    done = []
    extensions = paths.user / "myExtensions.jss"
    if extensions.exists():
        text = extensions.read_text(encoding="utf-8-sig", errors="surrogateescape")
        stripped = USE_RE.sub("", text)
        shared = paths.shared_extensions.read_text(encoding="utf-8-sig", errors="surrogateescape") if paths.shared_extensions else None
        if shared is not None and stripped.replace("\r\n", "\n") == shared.replace("\r\n", "\n"):
            # Only our line set it apart from the shared file: remove the copy.
            extensions.unlink()
            extensions.with_suffix(".jsb").unlink(missing_ok=True)
            done.append(f"Removed {extensions}")
        elif stripped != text:
            extensions.write_text(stripped, encoding="utf-8", errors="surrogateescape", newline="")
            compile_script(paths, extensions)
            done.append(f"Removed the bridge line from {extensions}")
    for name in ("jawsmcp.jss", "jawsmcp.jsb"):
        f = paths.user / name
        if f.exists():
            f.unlink()
            done.append(f"Removed {f}")
    return done


def main() -> int:
    parser = argparse.ArgumentParser(prog="jawsmcp-install", description="Install the JAWS MCP bridge script into your JAWS user settings.")
    parser.add_argument("--jaws-version", help="JAWS version folder, such as 2027. Default: the newest installed.")
    parser.add_argument("--language", default="enu", help="JAWS language folder. Default: enu.")
    parser.add_argument("--uninstall", action="store_true", help="Remove the bridge script.")
    args = parser.parse_args()
    try:
        paths = Paths(args.jaws_version, args.language)
        steps = uninstall(paths) if args.uninstall else install(paths)
        for step in steps or ["Nothing to do."]:
            print(step)
        from .bridge import jaws_running

        if not jaws_running():
            print("JAWS is not running. The change takes effect the next time it starts.")
        elif args.uninstall:
            print("Restart JAWS to unload the bridge.")
        elif reload_jaws():
            print(f"JAWS {paths.version} reloaded its scripts and the bridge answers. Ready.")
        else:
            print("JAWS did not pick up the bridge yet. Restart JAWS to load it.")
    except InstallError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
