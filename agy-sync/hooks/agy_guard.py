"""Antigravity PreToolUse security guard migrated from Claude Code permissions.deny.

Enforces all 24 rules from Claude Code's permissions.deny, including glob patterns
and negation exemptions that Antigravity's native permissions.deny does not express:
  - Read(.env*) EXCEPT .env.example / .env.sample / .env.template
  - Read(//**/*.key|pem|p12|pfx|ppk), id_rsa, id_ed25519, id_ecdsa
  - Read(*api*key*), Read(*secret*)
  - Read(.history), .credentials.json, ~/.bash_history, ~/.python_history,
    ~/AppData/Roaming/Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt
  - Bash(sudo:*), Bash(rm -rf /)
"""
import fnmatch
import json
import os
import re
import sys

EXEMPT_BASENAMES = {".env.example", ".env.sample", ".env.template"}
DENY_EXTENSIONS = {".key", ".pem", ".p12", ".pfx", ".ppk"}
DENY_BASENAMES = {
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    ".history",
    ".credentials.json",
    ".bash_history",
    ".python_history",
}
DENY_GLOBS = ("*api*key*", "*secret*")
DENY_PATH_SUFFIXES = (
    "/.claude/.credentials.json",
    "/appdata/roaming/microsoft/windows/powershell/psreadline/consolehost_history.txt",
)

FILE_TOOLS = {"read_file", "view_file", "edit_file", "write_file"}
PATH_ARG_KEYS = ("Path", "path", "AbsolutePath", "TargetFile", "file_path", "filePath")

SUDO_RE = re.compile(r"(?:^|[;&|\n`]|&&|\|\||\$\()\s*sudo(?:\s|$)")
RM_ROOT_RE = re.compile(
    r"(?:^|[;&|\n`]|&&|\|\||\$\()\s*rm\s+"
    r"(?:(?:-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*|-[a-zA-Z]*f[a-zA-Z]*r[a-zA-Z]*)"
    r"|(?:-[a-zA-Z]*r[a-zA-Z]*\s+-[a-zA-Z]*f[a-zA-Z]*|-[a-zA-Z]*f[a-zA-Z]*\s+-[a-zA-Z]*r[a-zA-Z]*)"
    r"|(?:--recursive\s+--force|--force\s+--recursive))"
    r"(?:\s+--no-preserve-root)?\s+/(?:\*|\s|$|;|&|\|)"
)


def norm_path(raw):
    s = os.path.expanduser(str(raw or "").strip())
    s = s.replace("\\", "/")
    return s


def check_file_path(raw_path):
    p = norm_path(raw_path)
    if not p:
        return None
    p_low = p.lower()
    base = p.rsplit("/", 1)[-1]
    base_low = base.lower()

    if base_low in EXEMPT_BASENAMES:
        return None

    if base_low == ".env" or base_low.startswith(".env."):
        return f"Read(.env*): {base}"

    for ext in DENY_EXTENSIONS:
        if base_low.endswith(ext):
            return f"Read(**/*{ext}): {base}"

    if base_low in DENY_BASENAMES:
        return f"Read({base}): {base}"

    for pat in DENY_GLOBS:
        if fnmatch.fnmatchcase(base_low, pat):
            return f"Read({pat}): {base}"

    for suf in DENY_PATH_SUFFIXES:
        if p_low.endswith(suf):
            return f"Read(*{suf})"

    return None


def check_command(cmd):
    text = str(cmd or "")
    if not text:
        return None
    if SUDO_RE.search(text):
        return "Bash(sudo:*)"
    if RM_ROOT_RE.search(text):
        return "Bash(rm -rf /)"
    return None


def emit(obj):
    sys.stdout.buffer.write(json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n")
    sys.stdout.flush()


def main():
    raw = sys.stdin.buffer.read().decode("utf-8", "replace")
    data = json.loads(raw or "{}")
    tc = data.get("toolCall") or {}
    tool = tc.get("name") or ""
    args = tc.get("args") or {}

    violation = None
    if tool in FILE_TOOLS:
        for k in PATH_ARG_KEYS:
            val = args.get(k)
            if isinstance(val, str) and val:
                violation = check_file_path(val)
                if violation:
                    break
    elif tool == "run_command":
        cmd = args.get("CommandLine") or args.get("command") or ""
        violation = check_command(cmd)

    if violation:
        emit({"decision": "deny", "reason": f"Blocked by migrated permissions.deny rule ({violation})"})
    else:
        emit({"decision": "allow"})


if __name__ == "__main__":
    try:
        main()
    except Exception:
        emit({"decision": "allow"})
    sys.exit(0)
