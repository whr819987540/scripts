# Claude Code 通知 hook 安装步骤

`cc_notify.py` 是 Claude Code 的 hook：一轮跑完、等你授权或回答、出错时，告诉你是哪台机器上的哪个会话。通知渠道有终端响铃、OSC 777 桌面通知、Windows toast，以及经 ntfy 推送到手机。所有事件都由这一个脚本处理，事件类型从 hook 传入的 JSON 里读取。只用标准库，需要 Python 3。

| 文件 | 作用 |
|---|---|
| `cc_notify.sh` | hook 入口，所有机器的 hook 命令都是它。先选脚本：不是 Windows、且同目录有 `cc_notify_remote.py` 时，hook 事件交给 `cc_notify_remote.py`，否则交给 `cc_notify.py`；带参数的调用（`phone ...`）总是交给 `cc_notify.py`。再选 Python：有的机器只有 `python3`，有的只有 `python`，Windows 上还可能是 WindowsApps 里的占位程序，所以按 `python3`、`python`、`py` 的顺序挑第一个不在 WindowsApps 里的解释器 |
| `cc_notify.py` | 通知逻辑 |
| `cc_notify.json` | 各渠道的开关（JSONC，可以写注释）；缺少的键用 `cc_notify.py` 里的 `DEFAULTS`。默认 `"toast_sound": false`（静音弹窗）、`"toast_backend": "toast"`（可切换为 `"popup"`）。同步时只在本机没有时创建，已有就不动 |
| `cc_notify_toast.ps1` | Windows 原生 toast 子进程（`toast_backend="toast"`），见 [`cc_notify_toast.md`](cc_notify_toast.md) |
| `cc_notify_popup.py` | Windows 自绘轻量无动画弹窗子进程（`toast_backend="popup"`），点击 0ms 瞬消、不抢焦点，见 [`cc_notify_popup.md`](cc_notify_popup.md) |
| `cc_notify_remote.py` | 不在仓库里，只放在经 ssh 把通知交给 Windows 中继的机器（如 Ubuntu）上。它复用同目录的 `cc_notify.py`，只把 toast 和 ntfy 改为写 `~/.cc/notify/events.jsonl`，由 Windows 上的中继读取后弹出。有没有这个文件，决定了 `cc_notify.sh` 在这台机器上跑哪个脚本 |

通常由 [`sync.py`](../sync.md) 把这些文件一并同步到 `~/.claude/hooks/`，`hooks` 配置也在 [`shared-settings.json`](../shared-settings.json) 里。下面是手动安装的步骤。

1. 下载到 `~/.claude/hooks`。设置了 `CLAUDE_CONFIG_DIR` 也放这里，因为 hook 命令写的是 `$HOME/.claude`。

   ```bash
   mkdir -p "$HOME/.claude/hooks"
   base=https://gitee.com/hit_whr/scripts/raw/main/claude-sync-settings/hooks
   for f in cc_notify.sh cc_notify.py cc_notify_toast.ps1 cc_notify_popup.py; do
       curl -fsSL "$base/$f" -o "$HOME/.claude/hooks/$f"
   done
   # cc_notify.json 只在没有时下载，不覆盖本机已填的 topic
   [ -f "$HOME/.claude/hooks/cc_notify.json" ] || curl -fsSL "$base/cc_notify.json" -o "$HOME/.claude/hooks/cc_notify.json"
   ```

   经 ssh 把通知交给 Windows 中继的机器（如 Ubuntu），还要把 `cc_notify_remote.py` 放进同一目录；仓库里没有这个文件。

2. 在本机的 `cc_notify.json` 里填 `ntfy.topic`，手机 ntfy App 订阅同一个 topic。topic 相当于订阅密码，仓库是公开的，所以仓库里这份留空，`topic` 为空时手机推送关闭。同步只在本机没有 `cc_notify.json` 时才创建它，填好的 topic 以后不会被盖掉。

   ```bash
   "${EDITOR:-vi}" "$HOME/.claude/hooks/cc_notify.json"
   ```

3. 在 `settings.json` 的 `hooks` 里为每个事件加同一条命令。完整列表照抄 `shared-settings.json`：`UserPromptSubmit`、`Stop`、`StopFailure`、`Notification`、`PreToolUse`（matcher 为 `AskUserQuestion|ExitPlanMode`）、`PostToolUse`（加 `"async": true`）、`SessionEnd`。其中一项长这样：

   ```json
   "Stop": [
     {"hooks": [{"type": "command", "command": "bash \"$HOME/.claude/hooks/cc_notify.sh\"", "timeout": 10}]}
   ]
   ```

4. 检查找到的 Python 和手机推送的状态，再发一条测试推送。

   ```bash
   bash "$HOME/.claude/hooks/cc_notify.sh" phone status
   bash "$HOME/.claude/hooks/cc_notify.sh" phone test
   ```

   输出「找不到可用的 Python 3」时，装一个 Python 3，或者让 `python3`、`python`、`py` 中的一个指向它。想临时切换手机推送、不改配置时，用 `phone on|off|away [30m|2h|1d]`；用 `phone reset` 恢复成 `cc_notify.json` 里的 `ntfy.mode`。

5. 没收到通知时查日志。hook 出错不会打断 Claude Code，只会记到日志里。

   ```bash
   tail -n 20 "$HOME/.claude/state/cc-notify/cc_notify.log"
   ```
