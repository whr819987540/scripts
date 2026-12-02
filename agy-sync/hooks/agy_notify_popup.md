# Antigravity CLI 自绘无动画弹窗手动测试步骤

`agy_notify_popup.py` 是 `agy_notify.py` 在 Windows 上的可选弹窗后端：当 `agy_notify.json` 中 `"toast_backend"` 设为 `"popup"` 时启用（默认 `"toast"` 走 Windows 原生 Toast）。使用 Python 自带 `tkinter` + Win32 API 在右下角绘制不抢焦点的置顶卡片，点击卡片任意位置、`✕` 或「知道了」后 0ms 瞬消，无滑出动画；全部卡片关闭后进程自动退出。

下面的命令在 Windows PowerShell 里执行。

1. 确认脚本存在。

   ```powershell
   $popup = "$env:USERPROFILE\.gemini\antigravity-cli\hooks\agy_notify_popup.py"
   Test-Path $popup
   ```

2. 弹一条测试卡片（不抢焦点，点击任意位置即 0ms 瞬消）。

   ```powershell
   $json = '{"title":"测试 · agy_notify","lines":["本机 · 自绘弹窗测试","点击卡片任意位置或「知道了」立即关闭"],"tag":"manual-popup-test","sound":false,"persist":true}'
   $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))
   python -I $popup --payload $b64
   ```

3. 撤掉测试卡片。

   ```powershell
   $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('{"clear":true,"tag":"manual-popup-test"}'))
   python -I $popup --payload $b64
   ```

4. 在 `~/.gemini/antigravity-cli/hooks/agy_notify.json` 中切换弹窗后端，下次事件即生效，无需重启 `agy`：
   - `"toast_backend": "toast"`：使用 Windows 原生 Toast（默认）。
   - `"toast_backend": "popup"`：使用本脚本自绘无动画弹窗。

5. 排查问题时查看日志：

   ```powershell
   Get-Content "$env:USERPROFILE\.gemini\state\agy-notify\agy_notify.log" -Tail 20
   ```
