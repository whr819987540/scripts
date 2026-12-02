# Antigravity CLI 通知 hook 安装步骤

`agy_notify.py` 处理 Antigravity CLI 的 `SessionStart`、`PreInvocation`、`PreToolUse`、`PostToolUse`、`Stop` 事件，在回合完成、提问等待、出错中断或后台任务超时未唤醒时发送通知（终端 BEL、Windows 弹窗、ntfy 手机推送）。只用 Python 3 标准库。

| 文件 | 作用 |
|---|---|
| `agy_notify.sh` | Linux / macOS 统一入口：非 Windows 且同目录存在 `agy_notify_remote.py` 时，hook 事件（及 `--later`）交给 `agy_notify_remote.py`，否则交给 `agy_notify.py`；自动跳过 WindowsApps 占位 Python |
| `agy_notify.py` | 核心通知逻辑 |
| `agy_notify.json` | 通道开关（JSONC，支持注释）；默认 `"toast_sound": false`（静音弹窗）、`"toast_backend": "toast"`（可切换为 `"popup"`）。同步时仅在本机没有时创建 |
| `agy_notify_toast.ps1` | Windows 原生 Toast 子进程（`toast_backend="toast"`），见 [`agy_notify_toast.md`](agy_notify_toast.md) |
| `agy_notify_popup.py` | Windows 自绘轻量无动画弹窗子进程（`toast_backend="popup"`），点击 0ms 瞬消、不抢焦点，见 [`agy_notify_popup.md`](agy_notify_popup.md) |
| `agy_notify_remote.py` | 不在公开仓库里，只放在经 ssh 把通知交给 Windows 中继（`~/.cc-remote/cc_notify_relay.py`）的远端 Linux 机器上。它复用同目录的 `agy_notify.py`，把 toast / ntfy 写入 `~/.cc/notify/events.jsonl`（带 `"source": "agy"`），由 Windows 中继接收后以 `Antigravity CLI` 身份弹出 |

通常由 [`sync.py`](../sync.md) 一并同步到 `~/.gemini/antigravity-cli/hooks/`。下面是手动安装与排查步骤。

1. 下载脚本到 `~/.gemini/antigravity-cli/hooks/`。

   ```bash
   mkdir -p "$HOME/.gemini/antigravity-cli/hooks"
   base=https://gitee.com/hit_whr/scripts/raw/main/agy-sync/hooks
   for f in agy_notify.sh agy_notify.py agy_notify_toast.ps1 agy_notify_popup.py; do
       curl -fsSL "$base/$f" -o "$HOME/.gemini/antigravity-cli/hooks/$f"
   done
   chmod +x "$HOME/.gemini/antigravity-cli/hooks/agy_notify.sh"
   # agy_notify.json 只在没有时下载，不覆盖本机已填的 topic
   [ -f "$HOME/.gemini/antigravity-cli/hooks/agy_notify.json" ] || \
       curl -fsSL "$base/agy_notify.json" -o "$HOME/.gemini/antigravity-cli/hooks/agy_notify.json"
   ```

2. 在本机 `agy_notify.json` 中填写 `ntfy.topic`（仓库中留空，为空时关闭手机推送）。

   ```bash
   "${EDITOR:-vi}" "$HOME/.gemini/antigravity-cli/hooks/agy_notify.json"
   ```

3. 检查手机推送状态并发送测试推送：

   ```bash
   bash "$HOME/.gemini/antigravity-cli/hooks/agy_notify.sh" phone status
   bash "$HOME/.gemini/antigravity-cli/hooks/agy_notify.sh" phone test
   ```

   Windows PowerShell 下可直接执行：

   ```powershell
   python -I "$env:USERPROFILE\.gemini\antigravity-cli\hooks\agy_notify.py" phone status
   ```

4. 排查通知问题时查看日志：

   ```bash
   tail -n 20 "$HOME/.gemini/state/agy-notify/agy_notify.log"
   ```
