# Antigravity CLI 通知 hook 安装步骤

`agy_notify.py` 处理 Antigravity CLI 的 `SessionStart`、`PreInvocation`、`PreToolUse`、`PostToolUse`、`Stop` 事件，在回合完成、提问等待、出错中断或后台任务超时未唤醒时发送通知（终端 BEL、Windows 弹窗、ntfy 手机推送）。只用 Python 3 标准库。

| 文件 | 作用 |
|---|---|
| `agy_notify.sh` | Linux / macOS 统一入口：非 Windows 且同目录存在 `agy_notify_remote.py` 时，hook 事件（及 `--later`）交给 `agy_notify_remote.py`，否则交给 `agy_notify.py`；自动跳过 WindowsApps 占位 Python |
| `agy_notify.py` | 核心通知逻辑（内置子会话过滤，仅根会话触发通知） |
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

## 子会话过滤

子代理（`invoke_subagent`、`/teamwork`）与 Swarm Worker 也会触发 `PreInvocation`、`PreToolUse`、`PostToolUse`、`Stop` 等 hook。为避免后台子会话刷屏，仅根会话会发送通知和写入状态：

- **判定方式**：从 hook payload 的 `transcriptPath` / `artifactDirectoryPath` 向上定位 `brain/` 所在的配置目录（兼容多 profile 与不同 Antigravity 客户端，缺省回退到 `agy_notify.py` 所在目录的上级目录），以只读 URI（`?mode=ro`，可直接读取实时 WAL）查询 `conversation_summaries.db`：
  - `conversation_summaries` 表中 `parent_conversation_id` 非空或 `nesting_depth > 0`；或
  - `conversation_parents` 表中存在非空 `parent_id`。
- **静默返回**：命中子会话后跳过状态文件写入、响铃、弹窗与 ntfy 推送，直接输出合规 JSON（`PreToolUse` 输出 `{"decision": "allow"}`，其余事件输出 `{}`）；数据库缺失或查询异常时按根会话 fail-open，不影响正常通知。
- **调试**：创建 `~/.gemini/state/agy-notify/debug` 空文件后，日志会额外记录 `skip child <event> <sid前8位>`。
