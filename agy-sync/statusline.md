# Antigravity CLI 状态栏安装步骤

`statusline.py` 从标准输入读取 Antigravity CLI 传入的会话状态 JSON，输出带颜色的状态栏（终端较窄时自动折成两行并截断）：当前模式、模型与思考强度、目录与 Git 分支、上下文用量、输出速度、缓存命中率、累计 token 与估算费用、5h/7d 配额以及最近一次请求时间（所有时间均按 UTC 显示，末尾请求时间格式为 `HH:MM:SS MM-DD`）。只用 Python 3 标准库。

通常由 [`sync.py`](sync.md) 一并同步，下面是手动安装与测试步骤。

1. 下载脚本到 `~/.gemini/antigravity-cli/statusline.py`。

   ```bash
   agy_dir="$HOME/.gemini/antigravity-cli"
   mkdir -p "$agy_dir"
   curl -fsSL https://gitee.com/hit_whr/scripts/raw/main/agy-sync/statusline.py \
       -o "$agy_dir/statusline.py"
   ```

2. 在 `~/.gemini/antigravity-cli/settings.json` 中启用 `statusLine`（Windows 把 `python3` 换成 `python`，路径换成实际绝对路径）：

   ```json
   "statusLine": {
     "type": "command",
     "command": "python3 -I /home/<user>/.gemini/antigravity-cli/statusline.py",
     "enabled": true
   }
   ```

3. 用示例 JSON 测试输出：

   ```bash
   printf '{"model":{"display_name":"Gemini 4 Neon (High)"},"workspace":{"current_dir":"%s"},"context_window":{"total_input_tokens":12000,"context_window_size":1000000}}' "$PWD" |
       python3 -I "$agy_dir/statusline.py"
   ```
