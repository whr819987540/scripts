"""Antigravity CLI (agy) custom terminal title script.

Reads session state JSON from stdin and prints a concise single-line plain-text
title in the format: AGY · <folder_name>
"""
import json
import os
import sys


def folder_name(data):
    ws = data.get("workspace") if isinstance(data.get("workspace"), dict) else {}
    cwd = ws.get("current_dir") or ws.get("project_dir") or data.get("cwd") or ""
    if not isinstance(cwd, str) or not cwd.strip():
        return ""
    norm = os.path.normpath(cwd.strip())
    name = os.path.basename(norm)
    if not name:
        name = norm.rstrip("\\/") or norm
    return " ".join(name.split())


def main():
    title = "AGY"
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", "replace")
        data = json.loads(raw or "{}")
        if isinstance(data, dict):
            name = folder_name(data)
            if name:
                title = f"AGY · {name}"
    except Exception:
        title = "AGY"
    sys.stdout.buffer.write((title + "\n").encode("utf-8"))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
