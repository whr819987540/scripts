# agy-sync

在多台机器之间同步 Antigravity CLI（`agy`）的用户级配置：

| 远端（本目录） | 本机（`~/.gemini/antigravity-cli/`） |
|---|---|
| `shared-settings.json` | `settings.json`（按本机系统与路径展开模板占位符；`trustedWorkspaces` 在 `$keep` 中永不动） |
| `statusline.py` | `statusline.py`（自定义两行响应式状态栏，见 [`statusline.md`](statusline.md)） |
| `title.py` | `title.py`（自定义终端标题，见 [`title.md`](title.md)） |
| `hooks/hooks.json` | `hooks/hooks.json`（按本机系统展开命令：Windows 直接调 `python -I .../agy_notify.py`，Linux / macOS 走 `agy_notify.sh`） |
| `hooks/agy_guard.py` | `hooks/agy_guard.py`（敏感文件与高危命令拦截 hook，见 [`hooks/agy_guard.md`](hooks/agy_guard.md)） |
| `hooks/agy_notify.sh`、`agy_notify.py`、`agy_notify.json`、`agy_notify_toast.ps1`、`agy_notify_popup.py` | `hooks/` 下同名文件（通知 hook，见 [`hooks/agy_notify.md`](hooks/agy_notify.md)）；`agy_notify.json` 只在本机没有时创建 |

## 同步

在要同步的机器上运行下面一条命令，需要 Python 3.8+。脚本先从 GitHub 下载，5 秒内没有响应就改用 Gitee。

**通过本仓库的统一入口**（Linux / macOS）

```bash
source <(curl -fsSL https://gitee.com/hit_whr/scripts/raw/main/run.sh) agy-sync
```

**macOS / Linux**

```bash
f=$(mktemp) && { curl -fsSL -m 5 https://raw.githubusercontent.com/whr819987540/scripts/main/agy-sync/sync.py -o "$f" || curl -fsSL -m 15 https://gitee.com/hit_whr/scripts/raw/main/agy-sync/sync.py -o "$f"; } && python3 "$f"; rm -f "$f"
```

**Windows PowerShell**

```powershell
$f="$env:TEMP\agy-sync.py"; try { iwr https://raw.githubusercontent.com/whr819987540/scripts/main/agy-sync/sync.py -OutFile $f -TimeoutSec 5 -UseBasicParsing } catch { iwr https://gitee.com/hit_whr/scripts/raw/main/agy-sync/sync.py -OutFile $f -TimeoutSec 15 -UseBasicParsing }; python $f; Remove-Item $f
```

想先看差异、不写入，加 `--dry-run`。逐步执行的命令见 [`sync.md`](sync.md)。

## 比对规则与参数

与 [`claude-sync-settings/README.md`](../claude-sync-settings/README.md) 保持一致：

- **模板占位符**：`shared-settings.json` 与 `hooks/hooks.json` 使用 `{{HOME}}`、`{{AGY_DIR}}`、`{{PYTHON}}`、`{{AGY_NOTIFY_CMD}}`，同步时按当前机器展开，仓库里不放用户名和本机路径。
- **保留与忽略**：`trustedWorkspaces` 列在 `$keep` 中任何模式下都不动；`hooks/agy_notify.json` 只在本机没有时创建，防止覆盖已填写的 `ntfy.topic`；忽略记录保存在 `~/.gemini/antigravity-cli/.agy-sync-state.json`。
- **备份与编码**：写入前自动备份为 `*.bak-sync-<时间>`；`.ps1` 写入时自动加 UTF-8 BOM（适配 Windows PowerShell 5.1）。

| 参数 | 作用 |
|---|---|
| `--dry-run` | 只列出差异，不写入 |
| `--all` | 之前选了忽略的项也重新询问 |
| `--source auto\|github\|gitee` | 默认 `auto`：先 GitHub，超时或失败再用 Gitee |
| `--timeout 秒` | GitHub 的超时时间，默认 5 秒 |
| `--config-dir 目录` | 指定配置目录，默认 `~/.gemini/antigravity-cli` |
| `--base URL或目录` | 改从指定的 URL 前缀或本地目录读取，例如 `python sync.py --dry-run --base .` |

## 维护远端

编辑本目录下的 `shared-settings.json`、`statusline.py`、`title.py` 或 `hooks/` 下的文件后，在 scripts 仓库提交并推送到 [GitHub](https://github.com/whr819987540/scripts) 与 [Gitee](https://gitee.com/hit_whr/scripts)（`origin` 配置双 `pushurl` 后一次 `git push` 同时推送两个远端）。仓库是公开的，不要放入 `ntfy.topic`、token 或本机私有路径。
