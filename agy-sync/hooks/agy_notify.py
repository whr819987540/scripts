"""Antigravity CLI hook notifier migrated from ~/.claude/hooks/cc_notify.py.

Handles Antigravity camelCase hook payloads (SessionStart, PreInvocation, PreToolUse,
PostToolUse, Stop) and sends Windows Toast + ntfy push notifications while strictly
emitting valid Antigravity hook JSON on stdout.
"""
import base64
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "agy_notify.json")
FALLBACK_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".claude", "hooks", "cc_notify.json")
TOAST_SCRIPT = os.path.join(HERE, "agy_notify_toast.ps1")
POPUP_SCRIPT = os.path.join(HERE, "agy_notify_popup.py")
STATE_DIR = os.path.join(os.path.expanduser("~"), ".gemini", "state", "agy-notify")
POPUP_CARDS_DIR = os.path.join(STATE_DIR, "popup_cards")
LOG_PATH = os.path.join(STATE_DIR, "agy_notify.log")
PHONE_PATH = os.path.join(STATE_DIR, "phone.json")
CC_PHONE_PATH = os.path.join(os.path.expanduser("~"), ".claude", "state", "cc-notify", "phone.json")
DEBUG_FLAG = os.path.join(STATE_DIR, "debug")

LOG_MAX = 256 * 1024
STALE_SECONDS = 7 * 24 * 3600
WAIT_DEDUP = 15

DEFAULTS = {
    "bell": True,
    "toast": True,
    "toast_backend": "toast",
    "toast_sound": True,
    "toast_persist": True,
    "stop_min_seconds": 20,
    "bg_remind_minutes": 30,
    "machine": "",
    "ntfy": {
        "mode": "away",
        "away_minutes": 5,
        "server": "https://ntfy.sh",
        "topic": "",
        "token": "",
        "proxy": "",
        "priority": 4,
        "priority_done": 3,
        "priority_remind": 2,
        "detail": True,
    },
}
PHONE_MODES = {"on": "always", "always": "always", "off": "off", "away": "away", "auto": "away"}
WAIT_TOOLS = {
    "ask_question": "❓ 有问题问你",
    "AskUserQuestion": "❓ 有问题问你",
    "ExitPlanMode": "📋 计划待批准",
}
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def log(msg):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX:
            os.replace(LOG_PATH, LOG_PATH + ".1")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {msg}\n")
    except OSError:
        pass


_JSONC_BLOCK = r"/\*(?:[^*]|\*(?!/))*\*/"
_JSONC_LINE = r"//[^\n]*(?:\n|$)"
_JSONC_TOKEN = re.compile(
    rf'"(?:\\.|[^"\\])*"|{_JSONC_LINE}|{_JSONC_BLOCK}|,(?=(?:\s|{_JSONC_LINE}|{_JSONC_BLOCK})*[}}\]])'
)


def strip_jsonc(text):
    return _JSONC_TOKEN.sub(
        lambda m: m.group(0) if m.group(0).startswith('"') else "\n" * m.group(0).count("\n"),
        text,
    )


def load_config():
    cfg = json.loads(json.dumps(DEFAULTS))
    for path in (CONFIG_PATH, FALLBACK_CONFIG_PATH):
        try:
            with open(path, encoding="utf-8-sig") as f:
                user = json.loads(strip_jsonc(f.read()))
            for key, value in user.items():
                if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                    cfg[key].update(value)
                elif key in cfg:
                    cfg[key] = value
            return cfg
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as e:
            log(f"config ({path}): {e}")
            return cfg
    return cfg


def safe_name(s):
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(s))[:120] or "x"


def state_path(sid):
    return os.path.join(STATE_DIR, safe_name(sid) + ".json")


def load_state(sid):
    for _ in range(10):
        try:
            with open(state_path(sid), encoding="utf-8") as f:
                st = json.load(f)
            return st if isinstance(st, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            time.sleep(0.03)
    return None


def save_state(sid, st):
    os.makedirs(STATE_DIR, exist_ok=True)
    path = state_path(sid)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.03)
    try:
        os.remove(tmp)
    except OSError:
        pass
    raise PermissionError(f"state still locked: {path}")


def cleanup_stale(now):
    try:
        for name in os.listdir(STATE_DIR):
            if name in ("phone.json",):
                continue
            path = os.path.join(STATE_DIR, name)
            stale = now - os.path.getmtime(path) > (STALE_SECONDS if name.endswith(".json") else 3600)
            if name.endswith((".json", ".tmp")) and stale:
                os.remove(path)
    except OSError:
        pass


def oneline(text, limit):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def fmt_duration(sec):
    sec = int(max(0, sec))
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec // 60}m{sec % 60:02d}s"
    return f"{sec // 3600}h{sec % 3600 // 60:02d}m"


def profile_dirs_from_payload(transcript="", artifact_dir=""):
    """Locate candidate Antigravity profile directories containing conversation_summaries.db."""
    dirs = []
    seen = set()

    def add(path_str):
        if not path_str:
            return
        norm = os.path.normpath(str(path_str))
        if norm not in seen:
            seen.add(norm)
            dirs.append(norm)

    for raw in (transcript, artifact_dir):
        if not raw:
            continue
        cur = os.path.normpath(str(raw))
        while cur:
            parent = os.path.dirname(cur)
            if os.path.basename(cur).lower() == "brain" and parent and parent != cur:
                add(parent)
                break
            if not parent or parent == cur:
                break
            cur = parent

    add(os.path.dirname(HERE))
    return dirs


def is_child_conversation(sid, transcript="", artifact_dir=""):
    """Return True if sid is a child conversation (subagent / swarm worker) in conversation_summaries.db."""
    if not sid or sid == "unknown":
        return False
    for pdir in profile_dirs_from_payload(transcript, artifact_dir):
        db_path = os.path.join(pdir, "conversation_summaries.db")
        if not os.path.isfile(db_path):
            continue
        conn = None
        try:
            uri = Path(db_path).resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=0.5)
            row = conn.execute(
                "SELECT parent_conversation_id, nesting_depth "
                "FROM conversation_summaries WHERE conversation_id = ? LIMIT 1",
                (sid,),
            ).fetchone()
            if row is not None:
                parent_id, depth = row
                if str(parent_id or "").strip():
                    return True
                try:
                    if int(depth or 0) > 0:
                        return True
                except (TypeError, ValueError):
                    pass
                try:
                    prow = conn.execute(
                        "SELECT parent_id FROM conversation_parents WHERE conversation_id = ? LIMIT 1",
                        (sid,),
                    ).fetchone()
                    if prow is not None and str(prow[0] or "").strip():
                        return True
                except sqlite3.Error:
                    pass
                return False
            try:
                prow = conn.execute(
                    "SELECT parent_id FROM conversation_parents WHERE conversation_id = ? LIMIT 1",
                    (sid,),
                ).fetchone()
                if prow is not None and str(prow[0] or "").strip():
                    return True
            except sqlite3.Error:
                pass
        except (sqlite3.Error, OSError, ValueError):
            continue
        finally:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
    return False


def last_reply_from_transcript(transcript):
    """Best-effort extract last assistant response text from Antigravity transcript.jsonl."""
    if not transcript or not os.path.isfile(transcript):
        return ""
    try:
        with open(transcript, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 256 * 1024))
            chunk = f.read().decode("utf-8", "replace")
        for line in reversed(chunk.splitlines()):
            line = line.strip()
            if not line or "PLANNER_RESPONSE" not in line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("type") == "PLANNER_RESPONSE":
                text = obj.get("response") or obj.get("content") or obj.get("text") or ""
                if text:
                    return oneline(text, 120)
    except OSError:
        pass
    return ""


def machine_name(cfg):
    return cfg.get("machine") or os.environ.get("COMPUTERNAME") or socket.gethostname()


def terminal_label():
    if os.environ.get("SSH_CONNECTION"):
        return "SSH"
    if os.environ.get("WT_SESSION"):
        return "Windows Terminal"
    term = os.environ.get("TERM_PROGRAM", "")
    return {"vscode": "VS Code", "Tabby": "Tabby"}.get(term, term)


def spawn(args):
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if sys.platform != "win32":
        subprocess.Popen(args, start_new_session=True, **kw)
        return
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(args, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, **kw)
    except OSError:
        subprocess.Popen(args, creationflags=flags, **kw)


_spawn = spawn


def b64(obj):
    return base64.b64encode(json.dumps(obj, ensure_ascii=False).encode("utf-8")).decode("ascii")


def clear_popup_card(tag):
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(tag or "default"))[:80] or "default"
    try:
        os.remove(os.path.join(POPUP_CARDS_DIR, f"{safe}.json"))
    except OSError:
        pass


def spawn_toast(payload, cfg=None):
    if os.name != "nt":
        return
    backend = str((cfg or {}).get("toast_backend") or "toast").lower()
    if payload.get("clear"):
        clear_popup_card(payload.get("tag"))
        if backend == "popup":
            return
    if backend == "popup":
        spawn([sys.executable, "-I", POPUP_SCRIPT, "--payload", b64(payload)])
        return
    spawn([
        "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
        "-WindowStyle", "Hidden", "-File", TOAST_SCRIPT, "-Payload", b64(payload),
    ])


def idle_seconds():
    if sys.platform != "win32":
        return None
    import ctypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint32), ("dwTime", ctypes.c_uint32)]

    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    ctypes.windll.kernel32.GetTickCount.restype = ctypes.c_uint32
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000


def phone_mode(cfg, now):
    for ppath in (PHONE_PATH, CC_PHONE_PATH):
        try:
            with open(ppath, encoding="utf-8") as f:
                override = json.load(f)
            if override.get("mode") in PHONE_MODES.values() and now < (override.get("until") or float("inf")):
                return override["mode"], override.get("until"), True
        except (OSError, ValueError):
            continue
    return PHONE_MODES.get(str(cfg["ntfy"].get("mode")), "always"), None, False


def phone_wanted(cfg, now):
    if not cfg["ntfy"].get("topic"):
        return False
    mode = phone_mode(cfg, now)[0]
    if mode == "away":
        idle = idle_seconds()
        return idle is None or idle >= float(cfg["ntfy"].get("away_minutes") or 0) * 60
    return mode == "always"


def ntfy_opener(n):
    proxy = n.get("proxy") or ""
    host = urllib.parse.urlsplit(n["server"]).hostname or ""
    bypass = urllib.request.proxy_bypass_environment(host) or (
        sys.platform == "win32" and urllib.request.proxy_bypass_registry(host)
    )
    if proxy == "none" or (not proxy and bypass):
        proxies = {}
    elif proxy:
        proxies = {"http": proxy, "https": proxy}
    else:
        env = urllib.request.getproxies_environment()
        found = env if ("https" in env or "http" in env) else (
            urllib.request.getproxies_registry() if sys.platform == "win32" else {}
        )
        proxies = {k: v for k, v in found.items() if k in ("http", "https")}
    return urllib.request.build_opener(urllib.request.ProxyHandler(proxies))


def send_ntfy(note, cfg):
    n = cfg["ntfy"]
    lines = [note["where"]] + ([note["detail"]] if n.get("detail", True) and note["detail"] else [])
    body = {
        "topic": n["topic"],
        "title": f"{note['headline']} · {note['title']}",
        "message": "\n".join(lines),
        "priority": int(note.get("priority") or 3),
    }
    req = urllib.request.Request(
        n["server"].rstrip("/") + "/",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    if n.get("token"):
        req.add_header("Authorization", "Bearer " + n["token"])
    with ntfy_opener(n).open(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def ring_bell():
    """Write BEL (\x07) directly to the hosting terminal so Windows Terminal marks the tab with a bell."""
    if sys.platform != "win32":
        try:
            with open("/dev/tty", "wb", buffering=0) as tty:
                tty.write(b"\x07")
        except OSError:
            pass
        return

    import ctypes
    import ctypes.wintypes as wt

    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    k32.CreateFileW.restype = wt.HANDLE
    k32.CreateFileW.argtypes = [
        wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE,
    ]
    k32.WriteFile.argtypes = [
        wt.HANDLE, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.c_void_p,
    ]
    k32.CloseHandle.argtypes = [wt.HANDLE]

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wt.DWORD),
            ("cntUsage", wt.DWORD),
            ("th32ProcessID", wt.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wt.DWORD),
            ("cntThreads", wt.DWORD),
            ("th32ParentProcessID", wt.DWORD),
            ("pcPriClassBase", wt.LONG),
            ("dwFlags", wt.DWORD),
            ("szExeFile", wt.WCHAR * 260),
        ]

    invalid_handle = wt.HANDLE(-1).value
    target_pid = None
    try:
        snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
        if snap not in (0, None, invalid_handle):
            try:
                procs = {}
                pe = PROCESSENTRY32W()
                pe.dwSize = ctypes.sizeof(pe)
                if k32.Process32FirstW(snap, ctypes.byref(pe)):
                    while True:
                        procs[pe.th32ProcessID] = (pe.th32ParentProcessID, pe.szExeFile)
                        if not k32.Process32NextW(snap, ctypes.byref(pe)):
                            break
                pid = os.getpid()
                for _ in range(12):
                    if pid not in procs:
                        break
                    ppid, name = procs[pid]
                    if name.lower() in ("agy.exe", "agy"):
                        target_pid = pid
                        break
                    if ppid == 0 or ppid == pid:
                        break
                    pid = ppid
            finally:
                k32.CloseHandle(snap)
    except Exception:
        target_pid = None

    reattached = False
    try:
        if target_pid:
            buf = (wt.DWORD * 64)()
            n = k32.GetConsoleProcessList(buf, 64)
            cplist = {buf[i] for i in range(min(n, 64))}
            if target_pid not in cplist:
                k32.FreeConsole()
                reattached = bool(k32.AttachConsole(target_pid))

        h = k32.CreateFileW("CONOUT$", 0x40000000, 3, None, 3, 0, None)
        if h not in (0, None, invalid_handle):
            try:
                written = wt.DWORD(0)
                k32.WriteFile(h, b"\x07", 1, ctypes.byref(written), None)
            finally:
                k32.CloseHandle(h)
    except Exception as e:
        log(f"bell error: {type(e).__name__}: {e}")
    finally:
        if reattached:
            try:
                k32.FreeConsole()
            except Exception:
                pass


def announce(cwd, sid, st, cfg, now, label, headline, detail, kind):
    project = os.path.basename(os.path.normpath(cwd or "")) or "Antigravity"
    title = project
    where = " · ".join(x for x in (machine_name(cfg), project, terminal_label()) if x)
    priority = {"done": "priority_done", "remind": "priority_remind"}.get(kind, "priority")
    note = {
        "headline": headline,
        "title": title,
        "where": where,
        "detail": detail,
        "priority": cfg["ntfy"].get(priority),
    }
    push = phone_wanted(cfg, now)
    log(f"{label} {sid[:8]} {headline} | {title} | {detail[:60]}{' | 📱' if push else ''}")

    loud = kind != "remind"
    if cfg.get("bell") and loud:
        ring_bell()
    if cfg.get("toast") and os.name == "nt":
        spawn_toast({
            "title": f"{headline} · {title}",
            "lines": [where, detail],
            "tag": sid[:64],
            "sound": loud and bool(cfg.get("toast_sound")),
            "persist": loud and bool(cfg.get("toast_persist")),
        }, cfg)
        st["toasted"] = True
    if push:
        spawn([sys.executable, "-I", os.path.abspath(__file__), "--ntfy", b64(note)])


def later(job):
    time.sleep(max(0.0, float(job.get("wait") or 0)))
    sid = str(job["sid"])
    st = load_state(sid)
    quiet = (st or {}).get("quiet") or {}
    if quiet.get("at") != job["at"]:
        return
    del st["quiet"]
    now = time.time()
    detail = " · ".join(x for x in (f"已等 {fmt_duration(now - job['at'])}", st.get("last_reply")) if x)
    announce(job.get("cwd"), sid, st, load_config(), now, "Stop/remind", "⏳ 后台仍在运行", detail, "remind")
    save_state(sid, st)


def emit(obj):
    sys.stdout.buffer.write(json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n")
    sys.stdout.flush()


def handle_hook():
    raw = sys.stdin.buffer.read().decode("utf-8", "replace")
    p = json.loads(raw or "{}")
    event = p.get("hookEventName") or p.get("hook_event_name") or ""
    sid = str(p.get("conversationId") or p.get("session_id") or "unknown")
    cwd = p.get("cwd") or ((p.get("workspacePaths") or [""])[0])
    transcript = p.get("transcriptPath") or p.get("transcript_path") or ""
    artifact_dir = p.get("artifactDirectoryPath") or p.get("artifact_directory_path") or ""
    now = time.time()

    if os.path.exists(DEBUG_FLAG):
        tc = p.get("toolCall") or {}
        log(f"event {event} {sid[:8]} tool={tc.get('name', '')} reason={p.get('terminationReason', '')}")

    if event == "SessionStart":
        cleanup_stale(now)
        emit({})
        return

    if is_child_conversation(sid, transcript, artifact_dir):
        if os.path.exists(DEBUG_FLAG):
            log(f"skip child {event} {sid[:8]}")
        emit({"decision": "allow"} if event == "PreToolUse" else {})
        return

    loaded = load_state(sid)
    st = dict(loaded or {})

    cfg = load_config()

    if st.get("toasted") and event in ("PreInvocation", "PostToolUse"):
        st["toasted"] = False
        spawn_toast({"clear": True, "tag": sid[:64]}, cfg)

    if st.get("quiet") and event in ("PreInvocation", "PreToolUse", "PostToolUse"):
        del st["quiet"]

    def persist():
        if loaded is not None and st != loaded:
            save_state(sid, st)

    if event == "PreInvocation":
        user_input = str(p.get("lastUserInput") or "")
        if not st.get("turn_start") or st.get("stop_notified") or (user_input and user_input != st.get("last_input")):
            st.update(turn_start=now, stop_notified=False, last_input=user_input, last_reply="")
        persist()
        emit({})
        return

    if event == "PreToolUse":
        tc = p.get("toolCall") or {}
        tool = tc.get("name") or ""
        if tool in WAIT_TOOLS and now - st.get("wait_notified", 0) >= WAIT_DEDUP:
            st["wait_notified"] = now
            detail = ""
            args = tc.get("args") or {}
            questions = args.get("questions") or []
            if questions and isinstance(questions[0], dict):
                detail = questions[0].get("question") or ""
            announce(cwd, sid, st, cfg, now, f"PreToolUse/{tool}", WAIT_TOOLS[tool], oneline(detail, 120), "need")
            persist()
        emit({"decision": "allow"})
        return

    if event == "PostToolUse":
        persist()
        emit({})
        return

    if event == "Stop":
        reason = str(p.get("terminationReason") or "")
        err = str(p.get("error") or "")
        fully_idle = p.get("fullyIdle", True)
        reply = last_reply_from_transcript(transcript)
        st["last_reply"] = reply
        st.pop("quiet", None)

        if reason == "USER_CANCELED":
            st["stop_notified"] = True
            persist()
            emit({})
            return

        if reason == "ERROR" or err:
            st["stop_notified"] = True
            detail = oneline(err or reply or reason, 120)
            announce(cwd, sid, st, cfg, now, "Stop/ERROR", "❌ 出错中断", detail, "need")
            persist()
            emit({})
            return

        if fully_idle is False:
            remind = float(cfg.get("bg_remind_minutes") or 0) * 60
            st["quiet"] = {"at": now, "remind": remind}
            log(f"Stop {sid[:8]} quiet, fullyIdle=false")
            persist()
            if remind > 0 and loaded is not None:
                _spawn([
                    sys.executable, "-I", os.path.abspath(sys.argv[0]), "--later",
                    b64({"sid": sid, "at": now, "wait": remind, "cwd": cwd}),
                ])
            emit({})
            return

        start = st.get("turn_start")
        took = (now - start) if start else None
        st["stop_notified"] = True
        if took is None or took >= float(cfg.get("stop_min_seconds") or 0):
            if took is None:
                detail = reply
            else:
                detail = f"用时 {fmt_duration(took)} · {reply}" if reply else f"用时 {fmt_duration(took)}"
            announce(cwd, sid, st, cfg, now, f"Stop/{reason or '-'}", "✅ 已完成", detail, "done")
        persist()
        emit({})
        return

    emit({})


MODE_TEXT = {"always": "总是推送", "away": "离开电脑时才推", "off": "不推送"}


def parse_duration(text):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd]?)", text.strip().lower())
    if not m:
        raise ValueError(f"看不懂的时长 {text!r}，请用 30m / 2h / 1d")
    return float(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2) or "m"]


def phone_cli(args):
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = load_config()
    n = cfg["ntfy"]
    now = time.time()
    cmd = args[0].lower() if args else "status"

    if cmd in PHONE_MODES:
        try:
            until = now + parse_duration(args[1]) if len(args) > 1 else None
        except ValueError as e:
            print(e)
            return 2
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(PHONE_PATH, "w", encoding="utf-8") as f:
            json.dump({"mode": PHONE_MODES[cmd], "until": until}, f)
    elif cmd == "reset":
        try:
            os.remove(PHONE_PATH)
        except FileNotFoundError:
            pass
    elif cmd == "test":
        if not n.get("topic"):
            print(f"{CONFIG_PATH} 里 ntfy.topic 为空，先填一个")
            return 1
        note = {
            "headline": "🧪 测试推送",
            "title": "agy_notify",
            "priority": n.get("priority"),
            "where": f"{machine_name(cfg)} · {time.strftime('%H:%M:%S')}",
            "detail": "Antigravity CLI 通知测试",
        }
        try:
            reply = send_ntfy(note, cfg)
        except Exception as e:
            print(f"发送失败：{type(e).__name__}: {e}")
            return 1
        print(f"已发送到 {n['server'].rstrip('/')}/{n['topic']}（消息 id {reply.get('id')}）")
        return 0
    elif cmd != "status":
        print("用法：agy_notify.py phone [on|off|away|reset|status|test] [30m|2h|1d]")
        return 2

    if not n.get("topic"):
        print("手机推送：关闭（ntfy.topic 为空）")
        return 0
    mode, until, overridden = phone_mode(cfg, now)
    print(f"手机推送：{MODE_TEXT[mode]}（{mode}）")
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["phone"]:
        sys.exit(phone_cli(sys.argv[2:]))
    try:
        if sys.argv[1:2] == ["--later"]:
            later(json.loads(base64.b64decode(sys.argv[2]).decode("utf-8")))
        elif len(sys.argv) == 3 and sys.argv[1] == "--ntfy":
            send_ntfy(json.loads(base64.b64decode(sys.argv[2]).decode("utf-8")), load_config())
        else:
            handle_hook()
    except Exception as e:
        log(f"hook error: {type(e).__name__}: {e}")
        try:
            emit({"decision": "allow"})
        except Exception:
            pass
    sys.exit(0)
