# Antigravity CLI 终端标题脚本安装步骤

`title.py` 从标准输入读取会话 JSON，输出单行纯文本标题 `AGY · <当前目录名>`，用于 Windows Terminal 等终端的标签页标题显示。

通常由 [`sync.py`](sync.md) 一并同步，下面是手动安装与测试步骤。

1. 下载脚本到 `~/.gemini/antigravity-cli/title.py`。

   ```bash
   agy_dir="$HOME/.gemini/antigravity-cli"
   mkdir -p "$agy_dir"
   curl -fsSL https://gitee.com/hit_whr/scripts/raw/main/agy-sync/title.py \
       -o "$agy_dir/title.py"
   ```

2. 在 `~/.gemini/antigravity-cli/settings.json` 中启用 `title`：

   ```json
   "title": {
     "type": "command",
     "command": "python3 -I /home/<user>/.gemini/antigravity-cli/title.py",
     "enabled": true
   }
   ```

3. 用示例 JSON 测试输出，应打印 `AGY · <目录名>`：

   ```bash
   printf '{"workspace":{"current_dir":"%s"}}' "$PWD" | python3 -I "$agy_dir/title.py"
   ```
