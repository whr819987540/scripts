# Antigravity CLI (agy) 配置同步步骤

`sync.py` 读取本目录的 `shared-settings.json`、`statusline.py`、`title.py` 和 `hooks/` 下的文件，按本机系统与路径展开占位符后，与 `~/.gemini/antigravity-cli/` 比对并逐项确认写入（写入前自动备份）。`trustedWorkspaces` 在 `$keep` 中任何模式下都不动，`hooks/agy_notify.json` 仅在本机没有时创建。需要 Python 3.8+。

1. 下载同步脚本。先试 GitHub，5 秒内无响应则改用 Gitee。

   ```bash
   curl -fsSL -m 5 https://raw.githubusercontent.com/whr819987540/scripts/main/agy-sync/sync.py \
       -o /tmp/agy-sync.py ||
   curl -fsSL -m 15 https://gitee.com/hit_whr/scripts/raw/main/agy-sync/sync.py \
       -o /tmp/agy-sync.py
   ```

2. 只看差异、不写入。

   ```bash
   python3 /tmp/agy-sync.py --dry-run
   ```

3. 正式同步。选 `[a]` 全部应用（删除项仍逐项确认），或选 `[e]` 逐项确认。

   ```bash
   python3 /tmp/agy-sync.py
   ```

   如需同步到非默认目录，加 `--config-dir 目录`；想重新询问之前忽略的项，加 `--all`。

4. 检查备份文件（写入前自动生成 `*.bak-sync-<时间>`）。

   ```bash
   ls -t "$HOME/.gemini/antigravity-cli/"*.bak-sync-* "$HOME/.gemini/antigravity-cli/hooks/"*.bak-sync-* 2>/dev/null | head -n 5
   ```

5. 删除临时下载的脚本。

   ```bash
   rm -f /tmp/agy-sync.py
   ```

调试本目录未推送的改动时，可在仓库根目录运行：

```bash
python3 agy-sync/sync.py --dry-run --base agy-sync
```

也可以通过统一入口一次完成：

```bash
source <(curl -fsSL https://gitee.com/hit_whr/scripts/raw/main/run.sh) agy-sync
source <(curl -fsSL https://gitee.com/hit_whr/scripts/raw/main/run.sh) agy-sync --dry-run
```
