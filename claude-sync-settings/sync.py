#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""claude-sync：把远端共用的 Claude Code 用户级配置同步到本机。

远端（公开仓库）放 shared-settings.json、statusline.sh 和 hooks/ 下的通知 hook：
  - shared-settings.json -> <配置目录>/settings.json。开始比对前列出本机的配置目录让你选一个，每次只改一个：
    ~/.claude、rec 的各个账号（~/.rec/claude/accounts/*/config）和 CLAUDE_CONFIG_DIR；
    直接回车选 CLAUDE_CONFIG_DIR，未设置时选 ~/.claude。--config-dir 可以跳过选择
  - statusline.sh、hooks/* -> ~/.claude 下的同名路径。共享配置里的命令写的是
    $HOME/.claude/...，所以这些文件不跟 CLAUDE_CONFIG_DIR 走。hooks/cc_notify.json 只在本机没有时创建

比对规则：
  - 按完整路径比对（如 env.ANTHROPIC_MODEL）：本机缺的算「新增」，值不同算「修改」
  - 数组只补本机缺少的元素；本机独有的 key 和数组元素不删除，除非远端在 $remove 里列出
  - 严格比对（运行时询问是否开启）：本机有、共享配置没有的 key 和数组元素都列为删除，此时 $remove 不生效
  - 远端 $keep 列出的 key（比如 rec 写进 env 的代理和 CA 证书）在任何模式下都不新增、不修改、不删除
  - 每一处新增、修改、删除都先列出来，经你确认后才写入，写入前自动备份；删除总是逐项确认
  - 选了「忽略」的项记在 <配置目录>/.claude-sync-state.json，远端值不变就不再询问

只用标准库，Python 3.8+，Windows / macOS / Linux 通用。
"""

import argparse
import copy
import datetime
import difflib
import hashlib
import json
import os
import re
import shutil
import socket
import stat
import sys
import tempfile
import textwrap
import time
import urllib.error
import urllib.request
from pathlib import Path

# 按顺序尝试：默认 GitHub，超时或失败再用 Gitee
SOURCES = [
    ("GitHub", "https://raw.githubusercontent.com/whr819987540/scripts/main/claude-sync-settings/"),
    ("Gitee", "https://gitee.com/hit_whr/scripts/raw/main/claude-sync-settings/"),
]
FALLBACK_TIMEOUT = 15  # GitHub 之外的来源给更宽的超时
SHARED_SETTINGS = "shared-settings.json"
# 远端文件名 -> 本机文件名（相对于 ~/.claude，见 files_dir）
SHARED_FILES = [
    ("statusline.sh", "statusline.sh"),
    ("hooks/cc_notify.sh", "hooks/cc_notify.sh"),
    ("hooks/cc_notify.py", "hooks/cc_notify.py"),
    ("hooks/cc_notify.json", "hooks/cc_notify.json"),
    ("hooks/cc_notify_toast.ps1", "hooks/cc_notify_toast.ps1"),
    ("hooks/cc_notify_popup.py", "hooks/cc_notify_popup.py"),
]
# 只在本机没有时创建、已有就不再比对的文件：各机器自己填的内容（比如 ntfy topic）不能被仓库版本盖掉
CREATE_ONLY = {"hooks/cc_notify.json"}
# 写入时加 UTF-8 BOM 的后缀：Windows PowerShell 5.1 读没有 BOM 的脚本会按系统代码页解码，中文变乱码。
# 读取两边时都去掉 BOM 再比较，所以 BOM 不会被当成差异
BOM_SUFFIXES = (".ps1",)
STATE_FILE = ".claude-sync-state.json"
REMOVE_KEY = "$remove"  # 远端专用：列出要从本机删除的 key / 数组元素，不写进本机
KEEP_KEY = "$keep"  # 远端专用：列出本机永远不动的 key（机器专属的代理等），严格比对也不删，不写进本机
SIMPLE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
MISSING = object()


# ---------------------------------------------------------------- 基础工具

def same_path(a, b):
    return os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))


def tilde(path):
    """家目录下的路径显示成 ~/...，列表短一些。"""
    try:
        return str(Path("~") / path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def account_email(path):
    """从配置目录的 .claude.json 读登录邮箱，用来区分 rec 的各个账号；读不到返回空串。"""
    try:
        with open(str(path), encoding="utf-8-sig") as f:
            return (json.load(f).get("oauthAccount") or {}).get("emailAddress") or ""
    except (OSError, ValueError, AttributeError):
        return ""


def config_dirs():
    """本机可选的配置目录 [(路径, 说明)] 和默认项下标。

    候选：~/.claude、rec 的各个账号（~/.rec/claude/accounts/<id>/config），以及不在其中的 CLAUDE_CONFIG_DIR。
    默认项和 Claude Code 自己的规则一致：设置了 CLAUDE_CONFIG_DIR 时是它，否则是 ~/.claude。
    """
    home = Path.home()
    dirs = [(home / ".claude", ["直接运行 claude 时使用"])]
    rec = home / ".rec" / "claude"
    try:
        current = (rec / "current").read_text(encoding="utf-8").strip()
    except OSError:
        current = ""
    for d in sorted((rec / "accounts").glob("*/config")):
        if not d.is_dir():
            continue
        account = d.parent.name
        note = ["rec 账号 " + account]
        email = account_email(d / ".claude.json")
        if email:
            note[0] += "（%s）" % email
        if account == current:
            note.append("rec 当前账号")
        dirs.append((d, note))

    default = 0
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        env_dir = Path(env).expanduser()
        default = next((i for i, (d, _) in enumerate(dirs) if same_path(d, env_dir)), None)
        if default is None:
            dirs.append((env_dir, []))
            default = len(dirs) - 1
        dirs[default][1].append("当前 CLAUDE_CONFIG_DIR")
    return [(d, "，".join(note)) for d, note in dirs], default


def choose_config_dir(given):
    """确定这次改哪个配置目录：给了 --config-dir 就用它；只有一个候选时直接用；否则列出来让你选。

    返回 None 表示你选了退出。
    """
    if given:
        return Path(given).expanduser()
    dirs, default = config_dirs()
    if len(dirs) == 1:
        return dirs[0][0]
    print("选择要同步的配置目录（每次只改一个）：")
    for i, (d, note) in enumerate(dirs, 1):
        if not (d / "settings.json").exists():
            note += ("，" if note else "") + "还没有 settings.json"
        print("  %d. %s%s" % (i, tilde(d), "  " + note if note else ""))
    while True:
        try:
            ans = input("输入编号，直接回车选 %d，q 退出 > " % (default + 1)).strip().lower()
        except EOFError:
            print()
            return None
        if ans == "":
            return dirs[default][0]
        if ans == "q":
            return None
        if ans.isdigit() and 1 <= int(ans) <= len(dirs):
            return dirs[int(ans) - 1][0]
        print("  请输入 1-%d，或 q 退出" % len(dirs))


def files_dir():
    """SHARED_FILES 的本机目录。共享配置里的 statusLine / hooks 命令写死了 $HOME/.claude，
    所以不跟 CLAUDE_CONFIG_DIR 走，否则同步过去的文件不会被用到。"""
    return Path.home() / ".claude"


def canon(value):
    """JSON 值的规范文本，用来判断相等、计算指纹。"""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def short(value, limit=90):
    s = json.dumps(value, ensure_ascii=False)
    return s if len(s) <= limit else s[:limit - 1] + "…"


def fmt_path(path):
    out = ""
    for key in path:
        if SIMPLE_KEY.match(key):
            out += ("." if out else "") + key
        else:
            out += "[%s]" % json.dumps(key, ensure_ascii=False)
    return out


def udiff(old, new, name):
    return list(difflib.unified_diff(
        old.splitlines(), new.splitlines(), "本机/" + name, "远端/" + name, lineterm=""))


def why(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return "HTTP %d" % exc.code
    if isinstance(exc, urllib.error.URLError):
        exc = exc.reason
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "超时"
    return str(exc) or type(exc).__name__


def atomic_write(path, text, mode=None):
    """先写临时文件再替换，避免写到一半留下坏文件。符号链接写到它指向的文件，链接本身保留。"""
    path = Path(os.path.realpath(str(path)))
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None and path.exists():
        mode = stat.S_IMODE(path.stat().st_mode)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if mode is not None and os.name != "nt":
            os.chmod(tmp, mode)
        os.replace(tmp, str(path))
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def backup(path, stamp):
    if not path.exists():
        return None
    dest = path.with_name(path.name + ".bak-sync-" + stamp)
    shutil.copy2(str(path), str(dest))
    return dest


def ask(prompt, valid):
    while True:
        try:
            ans = input(prompt).strip().lower()
        except EOFError:
            print()
            return "q"
        if ans in valid:
            return ans
        print("  请输入 " + " / ".join(valid))


# ---------------------------------------------------------------- 读取

def read_source(base, name, timeout):
    """从 URL 前缀或本地目录读一个文件，返回统一成 LF 换行的文本。"""
    if not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", base):
        text = (Path(base) / name).read_bytes().decode("utf-8-sig")
    else:
        url = base.rstrip("/") + "/" + name
        if url.startswith("http"):
            url += "?t=%d" % time.time()  # 绕过 CDN 缓存，拿到最新版本
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (claude-sync)"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8-sig")
        if text.lstrip()[:20].lower().startswith(("<!doctype", "<html")):
            raise ValueError("返回的是网页而不是文件内容")
    return text.replace("\r\n", "\n")


def load_remote(args):
    if args.base:
        sources = [("指定来源", args.base)]
    elif args.source == "auto":
        sources = SOURCES
    else:
        sources = [s for s in SOURCES if s[0].lower() == args.source]
    for i, (name, base) in enumerate(sources):
        timeout = args.timeout if name == "GitHub" else max(args.timeout, FALLBACK_TIMEOUT)
        try:
            remote = json.loads(read_source(base, SHARED_SETTINGS, timeout))
            if not isinstance(remote, dict):
                raise ValueError("%s 顶层不是 JSON 对象" % SHARED_SETTINGS)
        except Exception as exc:
            nxt = "，改用 %s" % sources[i + 1][0] if i + 1 < len(sources) else ""
            print("%s 拉取失败（%s）%s" % (name, why(exc), nxt))
            continue
        print("来源：%s  %s" % (name, base))
        return base, timeout, remote
    sys.exit("所有来源都拉取失败，未做任何改动。")


def load_local(path):
    if not path.exists():
        return {}
    raw = path.read_bytes().decode("utf-8-sig")
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        sys.exit("本机 %s 不是合法 JSON（第 %d 行第 %d 列：%s），先修好再同步。"
                 % (path, exc.lineno, exc.colno, exc.msg))
    if not isinstance(data, dict):
        sys.exit("本机 %s 顶层不是 JSON 对象，先修好再同步。" % path)
    return data


def load_state(path):
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(state, dict) and isinstance(state.get("ignored"), dict):
            return state
    except (OSError, ValueError):
        pass
    return {"ignored": {}}


# ---------------------------------------------------------------- 比对

class Change:
    """一处待同步的差异。kind: add / modify / append / file / remove / remove_item。

    remove 删除整个 key，local 是本机值；remove_item 删除数组里的一个元素，remote 是这个元素。
    """

    def __init__(self, kind, path, remote, local=None):
        self.kind = kind
        self.path = path  # settings 内的 key 路径（list）；file 时是本机文件名
        self.remote = remote
        self.local = local
        if kind == "file":
            self.key = "file:" + path
            self.hash = digest(remote)
        else:
            self.hash = digest(canon(remote))
            self.key = (("remove:" if self.removes else "settings:") + canon(path)
                        + ("#" + self.hash if kind in ("append", "remove_item") else ""))

    @property
    def removes(self):
        return self.kind in ("remove", "remove_item")

    def summary(self):
        if self.kind == "file":
            if self.local is None:
                return "[文件] %s（本机没有）" % self.path
            lines = udiff(self.local, self.remote, self.path)
            plus = sum(1 for l in lines if l.startswith("+") and not l.startswith("+++"))
            minus = sum(1 for l in lines if l.startswith("-") and not l.startswith("---"))
            return "[文件] %s（内容不同：+%d -%d 行）" % (self.path, plus, minus)
        p = fmt_path(self.path)
        if self.kind == "add":
            return "[新增] %s = %s" % (p, short(self.remote))
        if self.kind == "append":
            return "[新增] %s 追加 %s" % (p, short(self.remote))
        if self.kind == "remove":
            return "[删除] %s（本机值：%s）" % (p, short(self.local))
        if self.kind == "remove_item":
            return "[删除] %s 移除 %s" % (p, short(self.remote))
        return "[修改] %s：%s → %s" % (p, short(self.local), short(self.remote))

    def detail(self):
        """逐项确认时，值太长就把完整内容展开给你看。"""
        if self.kind == "file":
            if self.local is None:
                print("    远端文件 %d 行，将写入本机" % len(self.remote.splitlines()))
            return
        full = json.dumps(self.local if self.kind == "remove" else self.remote, ensure_ascii=False, indent=2)
        if self.kind == "modify":
            local = json.dumps(self.local, ensure_ascii=False, indent=2)
            if len(full) > 90 or len(local) > 90:
                print("    本机：\n" + textwrap.indent(local, "      "))
                print("    远端：\n" + textwrap.indent(full, "      "))
        elif len(full) > 90:
            print(textwrap.indent(full, "      "))

    def apply(self, settings):
        node = settings
        for key in self.path[:-1]:
            node = node[key]
        last = self.path[-1]
        value = copy.deepcopy(self.remote)
        if self.kind == "append":
            node[last].append(value)
        elif self.kind == "remove":
            del node[last]
        elif self.kind == "remove_item":
            node[last] = [x for x in node[last] if canon(x) != canon(value)]
        else:
            node[last] = value


def diff_settings(local, remote, path, out):
    for key, rv in remote.items():
        p = path + [key]
        if key not in local:
            out.append(Change("add", p, rv))
            continue
        lv = local[key]
        if isinstance(lv, dict) and isinstance(rv, dict):
            diff_settings(lv, rv, p, out)
        elif isinstance(lv, list) and isinstance(rv, list):
            have = {canon(x) for x in lv}
            for item in rv:
                c = canon(item)
                if c not in have:
                    have.add(c)
                    out.append(Change("append", p, item))
        elif canon(lv) != canon(rv):
            out.append(Change("modify", p, rv, lv))


def diff_extra(local, remote, path, out):
    """严格比对：本机有、共享配置没有的 key 和数组元素列为删除；两边都是对象时往下比。"""
    for key, lv in local.items():
        p = path + [key]
        if key not in remote:
            out.append(Change("remove", p, None, lv))
            continue
        rv = remote[key]
        if isinstance(lv, dict) and isinstance(rv, dict):
            diff_extra(lv, rv, p, out)
        elif isinstance(lv, list) and isinstance(rv, list):
            have = {canon(x) for x in rv}
            for item in lv:
                c = canon(item)
                if c not in have:
                    have.add(c)  # 本机有重复元素时只问一次，删除会一并去掉
                    out.append(Change("remove_item", p, item))


def lookup(obj, path):
    for key in path:
        if not isinstance(obj, dict) or key not in obj:
            return MISSING
        obj = obj[key]
    return obj


def parse_removals(spec):
    """把远端的 $remove 规范成 [(路径, 数组元素)]；数组元素为 MISSING 表示删整个 key。

    每条可以是点分路径 "env.ANTHROPIC_MODEL"，或 {"path": "permissions.deny", "item": "Read(...)"}
    删数组里的一个元素；key 本身含点时 path 写成数组，如 {"path": ["a.b", "c"]}。
    """
    out = []
    for entry in spec if isinstance(spec, list) else [spec]:
        path, item = entry, MISSING
        if isinstance(entry, dict):
            path, item = entry.get("path"), entry.get("item", MISSING)
        if isinstance(path, str):
            path = path.split(".")
        if not (isinstance(path, list) and path and all(isinstance(k, str) and k for k in path)):
            print("跳过无法识别的 %s 条目：%s" % (REMOVE_KEY, short(entry)))
            continue
        out.append((path, item))
    return out


def parse_keeps(spec):
    """把远端的 $keep 规范成路径列表。每条是点分路径 "env.HTTPS_PROXY"；key 本身含点时写成数组。"""
    out = []
    for entry in spec if isinstance(spec, list) else [spec]:
        path = entry.split(".") if isinstance(entry, str) else entry
        if not (isinstance(path, list) and path and all(isinstance(k, str) and k for k in path)):
            print("跳过无法识别的 %s 条目：%s" % (KEEP_KEY, short(entry)))
            continue
        out.append(path)
    return out


def touches_kept(change, keeps):
    """这处改动会不会动到 $keep 列出的 key：改动落在它上面或下面；或者删除、整体替换它的上级，
    而本机的上级里正好有它。"""
    if change.kind == "file":
        return False
    p = change.path
    for k in keeps:
        if p[:len(k)] == k:
            return True
        if change.kind in ("remove", "modify") and k[:len(p)] == p and lookup(change.local, k[len(p):]) is not MISSING:
            return True
    return False


def diff_removals(local, remote, removals, out):
    for path, item in removals:
        lv, rv = lookup(local, path), lookup(remote, path)
        if item is MISSING:
            if rv is not MISSING:
                print("%s 同时出现在共享配置里，跳过对它的删除" % fmt_path(path))
            elif lv is not MISSING:
                out.append(Change("remove", path, None, lv))
        elif isinstance(rv, list) and canon(item) in {canon(x) for x in rv}:
            print("%s 里的 %s 同时出现在共享配置里，跳过对它的删除" % (fmt_path(path), short(item)))
        elif isinstance(lv, list) and canon(item) in {canon(x) for x in lv}:
            out.append(Change("remove_item", path, item))


def diff_files(base, timeout, dest):
    out = []
    for remote_name, local_name in SHARED_FILES:
        try:
            text = read_source(base, remote_name, timeout)
        except Exception as exc:
            print("拉取 %s 失败（%s），本次跳过这个文件" % (remote_name, why(exc)))
            continue
        target = dest / local_name
        local = None
        if target.exists() and local_name in CREATE_ONLY:
            continue
        if target.exists():
            local = target.read_bytes().decode("utf-8-sig", "replace").replace("\r\n", "\n")
            if local == text:
                continue
        out.append(Change("file", local_name, text, local))
    return out


# ---------------------------------------------------------------- 交互

def review(pending, ignored, apply_rest=False, strict=False):
    """逐项确认。apply_rest 为真时非删除项直接应用，删除项总是单独询问；
    strict 为真时删除项多一个 s，跳过剩下的全部删除项。

    返回要应用的列表；选 q 时返回 None，表示什么都不写。
    """
    accepted, newly_ignored = [], {}
    total = len(pending)
    rest_note = "（删除项仍逐项确认）" if any(c.removes for c in pending) else ""
    skip_removals = False
    for i, c in enumerate(pending):
        if skip_removals and c.removes:
            continue
        if apply_rest and not c.removes:
            accepted.append(c)
            continue
        print("\n(%d/%d) %s" % (i + 1, total, c.summary()))
        c.detail()
        opts = ["y", "n", "i"]
        prompt = "  应用？[y] 是  [n] 本次跳过  [i] 忽略（远端不变就不再问）"
        if not c.removes:
            opts.append("a")
            prompt += "  [a] 这项及剩余全部应用" + rest_note
        elif strict:
            opts.append("s")
            prompt += "  [s] 这项及剩下的删除项都跳过"
        opts.append("q")
        prompt += "  [q] 退出不写入"
        if c.kind == "file" and c.local is not None:
            opts.append("d")
            prompt += "  [d] 看 diff"
        ans = ask(prompt + " > ", opts)
        while ans == "d":
            print("\n".join(udiff(c.local, c.remote, c.path)))
            ans = ask(prompt + " > ", opts)
        if ans == "q":
            return None
        if ans in ("y", "a"):
            accepted.append(c)
            apply_rest = apply_rest or ans == "a"
        elif ans == "i":
            newly_ignored[c.key] = c.hash
        elif ans == "s":
            skip_removals = True
    ignored.update(newly_ignored)
    return accepted


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    # `curl ... | python3 -` 时 stdin 是脚本本身，改从终端读回答
    if sys.argv[0] == "-" and os.name != "nt":
        try:
            sys.stdin = open("/dev/tty", encoding="utf-8")
        except OSError:
            pass

    ap = argparse.ArgumentParser(description="把远端共用的 Claude Code 用户级配置同步到本机，每项改动都需确认。")
    ap.add_argument("--dry-run", action="store_true", help="只列出差异，不写入")
    ap.add_argument("--all", action="store_true", help="之前选了忽略的项也重新询问")
    ap.add_argument("--source", choices=["auto", "github", "gitee"], default="auto",
                    help="默认 auto：先 GitHub，超时或失败再用 Gitee")
    ap.add_argument("--base", metavar="URL或目录", help="改从这个 URL 前缀或本地目录读取（调试或自建镜像用）")
    ap.add_argument("--timeout", type=float, default=5, help="GitHub 超时秒数，默认 5")
    ap.add_argument("--config-dir", metavar="目录",
                    help="直接同步这个配置目录下的 settings.json，不再询问；默认列出本机的配置目录让你选")
    args = ap.parse_args()

    cfg = choose_config_dir(args.config_dir)
    if cfg is None:
        print("未做任何改动。")
        return
    settings_path = cfg / "settings.json"
    state_path = cfg / STATE_FILE
    files = files_dir()

    local = load_local(settings_path)
    base, timeout, remote = load_remote(args)
    print("本机：%s" % settings_path)
    if files != cfg:
        print("共享文件：%s（statusLine、hooks 的命令写的是 $HOME/.claude）" % files)

    removals = parse_removals(remote.pop(REMOVE_KEY, []))
    keeps = parse_keeps(remote.pop(KEEP_KEY, []))
    strict = ask("\n开启严格比对？本机有、共享配置没有的 key 和数组元素会逐项询问是否删除，%s 不生效 [y/n] > "
                 % REMOVE_KEY, ["y", "n"]) == "y"
    changes = []
    diff_settings(local, remote, [], changes)
    changes += diff_files(base, timeout, files)
    if strict:
        diff_extra(local, remote, [], changes)
    else:
        diff_removals(local, remote, removals, changes)
    kept = [c for c in changes if touches_kept(c, keeps)]
    if kept:
        changes = [c for c in changes if c not in kept]
        print("按 %s 保留本机的 %d 项，不做改动：%s"
              % (KEEP_KEY, len(kept), "、".join(fmt_path(c.path) for c in kept)))

    state = load_state(state_path)
    ignored = state["ignored"]
    pending = changes if args.all else [c for c in changes if ignored.get(c.key) != c.hash]
    hidden = len(changes) - len(pending)
    hidden_note = "（另有 %d 项之前选了忽略且远端未变，加 --all 重新询问）" % hidden if hidden else ""

    if not pending:
        print("已是最新，没有需要同步的项。" + hidden_note)
        return
    print("\n发现 %d 处差异：" % len(pending))
    for i, c in enumerate(pending, 1):
        print("  %2d. %s" % (i, c.summary()))
    if hidden_note:
        print("  " + hidden_note)
    if args.dry_run:
        print("\n--dry-run：只列出差异，未写入。")
        return

    all_note = "（删除项仍逐项确认）" if any(c.removes for c in pending) else ""
    choice = ask("\n[a] 全部应用%s  [e] 逐项确认  [q] 退出 > " % all_note, ["a", "e", "q"])
    if choice == "q":
        print("未做任何改动。")
        return
    accepted = review(pending, ignored, apply_rest=choice == "a", strict=strict)
    if accepted is None:
        print("已退出，未做任何改动。")
        return

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    setting_changes = [c for c in accepted if c.kind != "file"]
    if setting_changes:
        bak = backup(settings_path, stamp)
        # 先删再改：远端把上级整体换掉时，删除不会落到新值上
        for c in sorted(setting_changes, key=lambda c: not c.removes):
            c.apply(local)
        atomic_write(settings_path, json.dumps(local, indent=2, ensure_ascii=False) + "\n")
        print("\n已写入 settings.json：%d 项%s" % (
            len(setting_changes), "（原文件备份为 %s）" % bak.name if bak else ""))
    for c in accepted:
        if c.kind == "file":
            target = files / c.path
            bak = backup(target, stamp)
            text = "\ufeff" + c.remote if target.suffix.lower() in BOM_SUFFIXES else c.remote
            atomic_write(target, text, mode=0o755 if target.suffix == ".sh" else None)
            print("已更新 %s%s" % (c.path, "（原文件备份为 %s）" % bak.name if bak else ""))
    for c in accepted:
        ignored.pop(c.key, None)
    atomic_write(state_path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")

    skipped = len(pending) - len(accepted)
    print("完成：应用 %d 项，跳过 %d 项。settings.json 的改动 Claude Code 通常会自动加载，没生效就重开会话。"
          % (len(accepted), skipped))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n已中断。")
        sys.exit(130)
