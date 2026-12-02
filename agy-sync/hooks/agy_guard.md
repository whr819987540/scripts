# Antigravity CLI 安全拦截 hook 安装步骤

`agy_guard.py` 是 `PreToolUse` 安全守卫 hook，用来补足 `agy` 原生 `permissions.deny` 无法表达的通配与豁免规则：

- 拦截读取/编辑 `.env*`（豁免 `.env.example`、`.env.sample`、`.env.template`）
- 拦截读取/编辑私钥与敏感文件（`*.key`、`*.pem`、`*.p12`、`*.pfx`、`*.ppk`、`id_rsa`、`id_ed25519`、`id_ecdsa`、`*api*key*`、`*secret*`、`.history`、`.credentials.json`、shell 历史文件）
- 拦截 `run_command` 中的 `sudo` 和 `rm -rf /`

通常由 [`sync.py`](../sync.md) 一并同步，下面是手动测试步骤。

1. 下载脚本到 `~/.gemini/antigravity-cli/hooks/agy_guard.py`。

   ```bash
   mkdir -p "$HOME/.gemini/antigravity-cli/hooks"
   curl -fsSL https://gitee.com/hit_whr/scripts/raw/main/agy-sync/hooks/agy_guard.py \
       -o "$HOME/.gemini/antigravity-cli/hooks/agy_guard.py"
   ```

2. 确认在 `hooks/hooks.json` 的 `sensitive-guard.PreToolUse` 中配置了 matcher `read_file|view_file|edit_file|write_file|run_command`。

3. 测试拦截与放行：

   ```bash
   # 应返回 deny
   printf '{"toolCall":{"name":"read_file","args":{"Path":"/tmp/.env"}}}' |
       python3 -I "$HOME/.gemini/antigravity-cli/hooks/agy_guard.py"

   # 豁免文件，应返回 allow
   printf '{"toolCall":{"name":"read_file","args":{"Path":"/tmp/.env.example"}}}' |
       python3 -I "$HOME/.gemini/antigravity-cli/hooks/agy_guard.py"
   ```
