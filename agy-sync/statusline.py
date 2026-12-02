"""Antigravity CLI (agy) custom status line migrated from Claude Code statusline.sh.

Displays:
  [cycle_mode] | model(effort) | cwd (git branch*) | ctx:in+out/max(pct) | decode:N | hit:cur/sess | tok:in+cache/out | [~]$X.XX | 5h:pct→reset | 7d:pct→reset | time [flag]

Supports responsive 2-line wrapping with ellipsis truncation based on terminal_width.
Reads JSON payload from stdin (UTF-8) and writes ANSI-colored UTF-8 to stdout.
Must never fail: agy disables the status line after consecutive failures.
"""
from datetime import date, datetime, timezone
import json
import os
import re
import statistics
import subprocess
import sys
import unicodedata

# Same ANSI 256 palette as ~/.claude/statusline.sh
C_RESET = "\033[0m"
C_MODEL = "\033[38;5;110m"
C_PATH = "\033[38;5;108m"
C_BRANCH = "\033[38;5;180m"
C_CTX = "\033[38;5;146m"
C_MID = "\033[38;5;180m"
C_PERF = "\033[38;5;244m"
C_TIME = "\033[38;5;103m"
C_WARN = "\033[38;5;173m"
C_PLAN = "\033[38;5;139m"

MODE_COLORS = {
    "auto": C_PATH,
    "plan": C_PLAN,
    "accept-edits": C_MID,
}

WINDOWS = os.name == "nt"
EFFORT_SUFFIX_RE = re.compile(r"\((?:low|medium|high|xhigh|max)\)\s*$", re.IGNORECASE)
CTX_SUFFIX_RE = re.compile(r"\s*\((\S+)\s+context\)", re.IGNORECASE)
WEEKDAYS = "一二三四五六日"


def g(obj, path, default=None):
    cur = obj
    for k in path.split("."):
        if not isinstance(cur, dict):
            return default
        cur = cur.get(k)
        if cur is None:
            return default
    return cur


def fmt_n(n):
    """143988 -> 144k, 2441 -> 2.4k, 1048576 -> 1M."""
    try:
        n = float(n)
    except Exception:
        return "?"
    for div, unit in ((1_000_000, "M"), (1000, "k")):
        if n >= div:
            v = n / div
            s = "%.1f" % v
            if s.endswith(".0") or v >= 100:
                s = "%d" % round(v)
            return s + unit
    return "%d" % int(n)


def norm(p):
    if WINDOWS:
        p = p.replace("\\", "/")
    return p.rstrip("/") or "/"


def display_path(cwd):
    cwd_n, home_n = norm(cwd), norm(os.path.expanduser("~"))
    a, b = (cwd_n.lower(), home_n.lower()) if WINDOWS else (cwd_n, home_n)
    if home_n not in ("", "/") and (a == b or a.startswith(b + "/")):
        return "~" + cwd_n[len(home_n):]
    return cwd_n


def git_branch(cwd):
    """-> 'main*' / 'a1b2c3d' (detached) / ''."""
    if not cwd or not os.path.isdir(cwd):
        return ""
    try:
        out = subprocess.run(
            ["git", "-C", cwd, "--no-optional-locks", "status", "--porcelain=v2", "--branch"],
            capture_output=True,
            timeout=1.5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return ""
    if out.returncode != 0:
        return ""
    head, oid, dirty = "", "", ""
    for line in out.stdout.decode("utf-8", "replace").splitlines():
        if line.startswith("# branch.head "):
            head = line[len("# branch.head "):]
        elif line.startswith("# branch.oid "):
            oid = line[len("# branch.oid "):]
        elif line and not line.startswith("#"):
            dirty = "*"
            break
    if head == "(detached)":
        head = oid[:7] if oid and oid != "(initial)" else ""
    return head + dirty if head else ""


def parse_ts(ts):
    if not ts or not isinstance(ts, str):
        return None
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def resolve_transcript_path(data):
    """Locate the actual transcript.jsonl, working around agy passing .gemini/antigravity/brain instead of antigravity-cli/brain."""
    candidates = []
    tp = data.get("transcript_path")
    if isinstance(tp, str) and tp:
        candidates.append(tp)
        # Swap .gemini/antigravity/brain <-> .gemini/antigravity-cli/brain (both / and \)
        for old, new in (
            (os.sep + ".gemini" + os.sep + "antigravity" + os.sep + "brain" + os.sep,
             os.sep + ".gemini" + os.sep + "antigravity-cli" + os.sep + "brain" + os.sep),
            ("/.gemini/antigravity/brain/", "/.gemini/antigravity-cli/brain/"),
            ("\\.gemini\\antigravity\\brain\\", "\\.gemini\\antigravity-cli\\brain\\"),
        ):
            if old in tp:
                candidates.append(tp.replace(old, new, 1))
    cid = data.get("conversation_id") or data.get("session_id")
    if isinstance(cid, str) and cid:
        home = os.path.expanduser("~")
        for app_dir in ("antigravity-cli", "antigravity"):
            candidates.append(os.path.join(home, ".gemini", app_dir, "brain", cid, ".system_generated", "logs", "transcript.jsonl"))
    seen = set()
    for cand in candidates:
        if cand in seen:
            continue
        seen.add(cand)
        if os.path.isfile(cand):
            return cand
    return ""


def quota_pieces(data):
    """Parse data['quota'] into Claude-Code-style (5h / 7d) pieces: [('5h:15%→23:48', color, False), ...]."""
    quota = data.get("quota")
    if not isinstance(quota, dict) or not quota:
        return []
    model_id = str(g(data, "model.id") or g(data, "model.display_name") or "").lower()
    if "gemini" in model_id:
        families = (("gemini-5h", "gemini-weekly"), ("3p-5h", "3p-weekly"))
    else:
        families = (("3p-5h", "3p-weekly"), ("gemini-5h", "gemini-weekly"))

    pair = None
    for k5, k7 in families:
        if isinstance(quota.get(k5), dict) or isinstance(quota.get(k7), dict):
            pair = (k5, k7)
            break
    if not pair:
        return []

    now = datetime.now(timezone.utc)
    out = []
    for label, key in (("5h", pair[0]), ("7d", pair[1])):
        b = quota.get(key)
        if not isinstance(b, dict) or b.get("disabled"):
            continue
        rem = b.get("remaining_fraction")
        if not isinstance(rem, (int, float)):
            continue
        used_pct = max(0.0, min(100.0, (1.0 - float(rem)) * 100.0))
        rt = parse_ts(b.get("reset_time"))
        if rt is not None and rt.year > 1970:
            rt_utc = rt.astimezone(timezone.utc)
            if rt_utc <= now:
                out.append(("%s:已重置" % label, C_PERF, False))
                continue
            if rt_utc.date() == now.date():
                reset_s = rt_utc.strftime("%H:%M")
            else:
                reset_s = "周" + WEEKDAYS[rt_utc.weekday()] + rt_utc.strftime("%H:%M")
            pct_i = int(round(used_pct))
            col = C_WARN if pct_i >= 80 else C_PERF
            out.append(("%s:%d%%→%s" % (label, pct_i, reset_s), col, False))
        else:
            # Placeholder epoch (1970-01-01) or missing reset_time -> window not active yet
            pct_i = int(round(used_pct))
            col = C_WARN if pct_i >= 80 else C_PERF
            out.append(("%s:%d%%" % (label, pct_i), col, False))
    return out


_TYPE_RE = re.compile(rb'"type"\s*:\s*"([^"]+)"')
_TS_RE = re.compile(rb'"(?:created_at|timestamp)"\s*:\s*"([^"]+)"')


def fmt_usd(v):
    if v >= 0.01:
        return "$%.2f" % v
    if v >= 0.001:
        return "$%.3f" % v
    return "<$0.001"


def model_pricing(model_name, prompt_tokens=0, ts=None):
    """Return (input, cache_read, output) USD per 1M tokens for list-price cost estimation."""
    m = str(model_name or "").lower().replace("_", "-").replace(" ", "-")
    if not m:
        return None
    d = ts.astimezone(timezone.utc).date() if ts is not None else datetime.now(timezone.utc).date()

    # Google Gemini official Standard-tier list prices (ai.google.dev/gemini-api/docs/pricing)
    if "4-neon" in m:
        return (3.00, 0.15, 15.00)
    if "4-hydrogen" in m:
        return (1.50, 0.075, 7.50)
    if "4-argon" in m or "4-carbon" in m:
        return (4.00, 0.20, 20.00) if d >= date(2026, 12, 1) else (2.00, 0.10, 10.00)
    if "3.6-flash" in m or "3-6-flash" in m:
        return (1.50, 0.15, 7.50) if d >= date(2027, 1, 1) else (0.75, 0.075, 3.75)
    if "3.1-pro" in m or "3-1-pro" in m or "3-pro" in m or "3.0-pro" in m:
        return (4.00, 0.40, 18.00) if prompt_tokens > 200_000 else (2.00, 0.20, 12.00)
    if "3-flash" in m or "3.0-flash" in m:
        return (0.50, 0.05, 3.00)
    if "2.5-pro" in m or "2-5-pro" in m:
        return (2.50, 0.25, 15.00) if prompt_tokens > 200_000 else (1.25, 0.125, 10.00)
    if "2.5-flash" in m or "2-5-flash" in m:
        return (0.30, 0.03, 2.50)

    # Anthropic Claude 3P list prices
    if "opus-5" in m:
        return (4.00, 0.20, 20.00)
    if "sonnet-5" in m:
        return (2.00, 0.10, 10.00)
    if "haiku-5" in m:
        return (0.50, 0.05, 2.50) if prompt_tokens > 100_000 else (0.10, 0.01, 0.50)
    if any(k in m for k in ("opus-4-5", "opus-4.5", "opus-4-6", "opus-4.6", "opus-4-7", "opus-4.7", "opus-4-8", "opus-4.8")):
        return (5.00, 0.50, 25.00)
    if "opus-4" in m:
        return (15.00, 1.50, 75.00)
    if "sonnet-4" in m:
        return (3.00, 0.30, 15.00)
    if "haiku-4" in m:
        return (1.00, 0.10, 5.00)
    return None


def mine_transcript(transcript, fallback_model=""):
    """Scan full Antigravity transcript.jsonl for session metrics.

    Returns dict with keys:
      decode_str, hit_sess, req_time, req_flag, last_hit_cur,
      tot_in, tot_cache, tot_out, est_cost (float or None).
    """
    res = {
        "decode_str": "n/a",
        "hit_sess": "n/a",
        "req_time": "--:--:--",
        "req_flag": "",
        "last_hit_cur": "n/a",
        "tot_in": 0,
        "tot_cache": 0,
        "tot_out": 0,
        "est_cost": None,
    }
    if not transcript or not os.path.isfile(transcript):
        return res

    pts = []
    tot_in = 0
    tot_cache = 0
    tot_out = 0
    est_cost_sum = 0.0
    priced_turns = 0
    last_hit_cur = "n/a"
    last_ts = None
    req_flag = ""
    pending_span = None  # (planner_ts, float(out_tokens)) waiting for next record ts

    def close_span(next_typ, next_ts):
        nonlocal pending_span
        if pending_span is None:
            return
        pt, pout = pending_span
        pending_span = None
        if next_typ not in ("USER_INPUT", "ERROR_MESSAGE") and next_ts is not None and next_ts > pt:
            span = (next_ts - pt).total_seconds()
            if 0 < span <= 600:
                pts.append((pout, span))

    try:
        with open(transcript, "rb") as f:
            for raw_line in f:
                if not raw_line or raw_line.isspace():
                    continue
                head = raw_line[:512]
                tm = _TYPE_RE.search(head)
                fast_typ = tm.group(1).decode("ascii", "ignore") if tm else None

                # Fast path: skip JSON-parsing huge GENERIC / USER_INPUT lines
                if fast_typ and fast_typ not in ("PLANNER_RESPONSE", "ERROR_MESSAGE"):
                    if pending_span is not None:
                        tsm = _TS_RE.search(head)
                        nt = parse_ts(tsm.group(1).decode("ascii", "ignore")) if tsm else None
                        close_span(fast_typ, nt)
                    continue

                try:
                    obj = json.loads(raw_line.decode("utf-8", "replace"))
                except Exception:
                    pending_span = None
                    continue
                if not isinstance(obj, dict):
                    continue

                typ = obj.get("type")
                ts = parse_ts(obj.get("created_at") or obj.get("timestamp"))
                if pending_span is not None:
                    close_span(typ, ts)

                if typ == "PLANNER_RESPONSE":
                    if ts is not None:
                        last_ts = ts
                        status = str(obj.get("status") or "").upper()
                        if status == "ERROR":
                            req_flag = "出错"
                        elif status in ("CANCELED", "CANCELLED"):
                            req_flag = "中断"
                        else:
                            req_flag = ""
                    inp = obj.get("input_tokens") or 0
                    cr = obj.get("cache_read_tokens") or 0
                    out = obj.get("output_tokens") or 0
                    inp_v = int(inp) if isinstance(inp, (int, float)) and inp > 0 else 0
                    cr_v = int(cr) if isinstance(cr, (int, float)) and cr > 0 else 0
                    out_v = int(out) if isinstance(out, (int, float)) and out > 0 else 0
                    denom = inp_v + cr_v
                    if denom > 0:
                        tot_in += inp_v
                        tot_cache += cr_v
                        last_hit_cur = "%.0f%%" % (cr_v / denom * 100.0)
                    if out_v > 0:
                        tot_out += out_v
                    if denom > 0 or out_v > 0:
                        rates = model_pricing(obj.get("model") or fallback_model, denom, ts)
                        if rates is not None:
                            est_cost_sum += (inp_v * rates[0] + cr_v * rates[1] + out_v * rates[2]) / 1_000_000.0
                            priced_turns += 1
                    if ts is not None and out_v > 0:
                        pending_span = (ts, float(out_v))
                elif typ == "ERROR_MESSAGE" and ts is not None:
                    last_ts = ts
                    req_flag = "出错"
    except Exception:
        return res

    pts = pts[-20:]
    slopes = [
        (y2 - y1) / (x2 - x1)
        for i, (x1, y1) in enumerate(pts)
        for (x2, y2) in pts[i + 1:]
        if abs(x2 - x1) >= 200
    ]
    if len(slopes) >= 5:
        slope = statistics.median(slopes)
        if slope > 0:
            res["decode_str"] = "%.0f" % (1.0 / slope)

    if (tot_in + tot_cache) > 0:
        res["hit_sess"] = "%.0f%%" % (tot_cache / (tot_in + tot_cache) * 100.0)

    if last_ts is not None:
        ut = last_ts.astimezone(timezone.utc)
        today = datetime.now(timezone.utc).date()
        res["req_time"] = ut.strftime("%H:%M:%S" if ut.date() == today else "%m-%d %H:%M:%S")

    res["req_flag"] = req_flag
    res["last_hit_cur"] = last_hit_cur
    res["tot_in"] = tot_in
    res["tot_cache"] = tot_cache
    res["tot_out"] = tot_out
    if priced_turns > 0:
        res["est_cost"] = est_cost_sum
    return res


def char_w(ch):
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def disp_w(s):
    return sum(char_w(ch) for ch in s)


def cut_right(s, max_w):
    """Longest prefix of s that fits in max_w columns -> (head, rest)."""
    n = 0
    for i, ch in enumerate(s):
        cw = char_w(ch)
        if n + cw > max_w:
            return s[:i], s[i:]
        n += cw
    return s, ""


def model_segment(data):
    model = g(data, "model.display_name") or g(data, "model.id") or ""
    if not model:
        return ""
    model = CTX_SUFFIX_RE.sub(r" \1", str(model))
    effort = g(data, "model.effort") or g(data, "effort.level") or ""
    if effort and not EFFORT_SUFFIX_RE.search(model):
        return "%s(%s)" % (model, effort)
    return model


def ctx_segment(data):
    size = g(data, "context_window.context_window_size")
    used = g(data, "context_window.total_input_tokens")
    out = g(data, "context_window.current_usage.output_tokens")
    pct = g(data, "context_window.used_percentage")
    if not isinstance(size, (int, float)) or size <= 0:
        return "ctx:n/a", C_CTX
    used = used if isinstance(used, (int, float)) else 0
    if not isinstance(pct, (int, float)):
        pct = used / size * 100.0
    out_part = ("+" + fmt_n(out)) if isinstance(out, (int, float)) and out > 0 else ""
    pct_s = ("%.1f%%" % pct) if 0 < pct < 10 else ("%.0f%%" % pct)
    color = C_WARN if pct >= 80 else C_MID if pct >= 50 else C_CTX
    return "ctx:%s%s/%s(%s)" % (fmt_n(used), out_part, fmt_n(size), pct_s), color


def layout(pieces, max_w):
    """Wrap pieces into at most 2 lines; truncate line 2 with '…'."""
    if not pieces:
        return ""
    if max_w < 20:
        return " ".join(c + t + C_RESET for t, c, _ in pieces)

    widths = [disp_w(t) for t, _, _ in pieces]
    n = len(pieces)
    out1 = []
    l2 = []
    used = 0
    k = 0

    while k < n:
        j = k + 1
        uw = widths[k]
        while j < n and pieces[j][2]:
            uw += 1 + widths[j]
            j += 1
        sep = 1 if used > 0 else 0
        if used + sep + uw <= max_w:
            for m in range(k, j):
                out1.append(pieces[m][1] + pieces[m][0] + C_RESET)
            used += sep + uw
            k = j
            continue
        if uw <= max_w:
            break
        for m in range(k, j):
            sep = 1 if used > 0 else 0
            if used + sep + widths[m] <= max_w:
                out1.append(pieces[m][1] + pieces[m][0] + C_RESET)
                used += sep + widths[m]
                continue
            if widths[m] <= max_w:
                l2.extend((pieces[x][0], pieces[x][1]) for x in range(m, j))
                break
            room = max_w - used - sep
            if room > 0:
                head, rest = cut_right(pieces[m][0], room)
                out1.append(pieces[m][1] + head + C_RESET)
                if rest:
                    l2.append((rest, pieces[m][1]))
            else:
                l2.append((pieces[m][0], pieces[m][1]))
            l2.extend((pieces[x][0], pieces[x][1]) for x in range(m + 1, j))
            break
        k = j
        break

    l2.extend((pieces[x][0], pieces[x][1]) for x in range(k, n))

    line1 = " ".join(out1)
    if not l2:
        return line1

    l2_w = [disp_w(t) for t, _ in l2]
    total = sum(l2_w) + max(0, len(l2) - 1)
    budget = max_w - 1 if total > max_w else max_w
    out2 = []
    used = 0
    for idx, (txt, col) in enumerate(l2):
        sep = 1 if used > 0 else 0
        if used + sep + l2_w[idx] <= budget:
            out2.append(col + txt + C_RESET)
            used += sep + l2_w[idx]
            continue
        room = budget - used - sep
        if room > 0:
            head, _ = cut_right(txt, room)
            out2.append(col + head + "…" + C_RESET)
        else:
            if out2:
                out2[-1] = out2[-1] + col + "…" + C_RESET
            else:
                out2.append(col + "…" + C_RESET)
        break

    line2 = " ".join(out2)
    return (line1 + "\n" + line2) if line1 else line2


def render(data):
    model_seg = model_segment(data)
    cwd = g(data, "workspace.current_dir") or data.get("cwd") or ""
    path = display_path(cwd) if cwd else "?"
    branch = git_branch(cwd)
    ctx_text, ctx_color = ctx_segment(data)

    # Current request cache hit rate from payload
    cu = g(data, "context_window.current_usage") or {}
    r = cu.get("cache_read_input_tokens") or 0
    c = cu.get("cache_creation_input_tokens") or 0
    i = cu.get("input_tokens") or 0
    denom = r + c + i
    hit_cur = ("%.0f%%" % (r / denom * 100.0)) if denom > 0 else "n/a"

    fallback_model = g(data, "model.id") or g(data, "model.display_name") or ""
    tr = mine_transcript(resolve_transcript_path(data), fallback_model)
    decode_str = tr["decode_str"]
    hit_sess = tr["hit_sess"]
    req_time = tr["req_time"]
    req_flag = tr["req_flag"]
    if hit_cur == "n/a" and tr["last_hit_cur"] != "n/a":
        hit_cur = tr["last_hit_cur"]

    # Cumulative session tokens (uncached input + cache read / output)
    tot_in = tr["tot_in"]
    tot_cache = tr["tot_cache"]
    tot_out = tr["tot_out"]
    payload_out = g(data, "context_window.total_output_tokens")
    if isinstance(payload_out, (int, float)) and payload_out > tot_out:
        tot_out = int(payload_out)
    if tot_in == 0 and tot_cache == 0 and denom > 0:
        tot_in = int(i + c)
        tot_cache = int(r)
    tok_str = (
        "tok:%s+%s/%s" % (fmt_n(tot_in), fmt_n(tot_cache), fmt_n(tot_out))
        if (tot_in + tot_cache + tot_out) > 0
        else ""
    )

    # Session USD cost: prefer native payload cost, fall back to transcript list-price estimate
    cost_usd = g(data, "cost.total_usd")
    if not isinstance(cost_usd, (int, float)):
        cost_usd = g(data, "cost.total_cost_usd")
    if isinstance(cost_usd, (int, float)) and cost_usd > 0:
        cost_str = fmt_usd(float(cost_usd))
    elif isinstance(tr["est_cost"], (int, float)) and tr["est_cost"] > 0:
        cost_str = "~" + fmt_usd(float(tr["est_cost"]))
    elif (tot_in + tot_cache + tot_out) > 0:
        rates = model_pricing(fallback_model, tot_in + tot_cache)
        if rates is not None:
            est = (tot_in * rates[0] + tot_cache * rates[1] + tot_out * rates[2]) / 1_000_000.0
            cost_str = ("~" + fmt_usd(est)) if est > 0 else ""
        else:
            cost_str = ""
    else:
        cost_str = ""

    pieces = []
    cycle_mode = data.get("cycle_mode")
    if isinstance(cycle_mode, str) and cycle_mode.strip():
        mode_s = cycle_mode.strip()
        mode_col = MODE_COLORS.get(mode_s.lower(), C_PERF)
        pieces.append(("[%s]" % mode_s, mode_col, False))
    if model_seg:
        pieces.append((model_seg, C_MODEL, False))
    pieces.append((path, C_PATH, False))
    if branch:
        pieces.append(("(%s)" % branch, C_BRANCH, True))
    pieces.append((ctx_text, ctx_color, False))
    pieces.append(("decode:%s" % decode_str, C_PERF, False))
    pieces.append(("hit:%s/%s" % (hit_cur, hit_sess), C_PERF, False))
    if tok_str:
        pieces.append((tok_str, C_PERF, False))
    if cost_str:
        pieces.append((cost_str, C_PERF, False))
    pieces.extend(quota_pieces(data))
    pieces.append((req_time, C_TIME, False))
    if req_flag:
        pieces.append((req_flag, C_WARN, True))

    reserve = int(os.environ.get("STATUSLINE_RESERVE", "2") or 2)
    term_w = data.get("terminal_width")
    if not isinstance(term_w, int) or term_w <= 0:
        try:
            term_w = int(os.environ.get("COLUMNS", "0") or 0)
        except ValueError:
            term_w = 0
    return layout(pieces, term_w - reserve if term_w > 0 else 0)


def main():
    raw = sys.stdin.buffer.read()
    try:
        data = json.loads(raw.decode("utf-8", "replace") or "{}")
        text = render(data if isinstance(data, dict) else {})
    except Exception:
        text = os.getcwd()
    sys.stdout.buffer.write(text.encode("utf-8") + b"\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
