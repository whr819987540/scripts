# Windows toast 子进程手动测试步骤

`cc_notify_toast.ps1` 由 `cc_notify.py` 在 Windows 上以 `powershell.exe -File cc_notify_toast.ps1 -Payload <base64>` 启动，用 Windows PowerShell 5.1 自带的 WinRT 弹 toast，不依赖 BurntToast。参数是 base64 编码的 UTF-8 JSON：

- 弹通知：`{"title", "lines": [...], "tag", "sound", "persist"}`。`persist` 为真时用 reminder 场景，开着勿扰也会弹出，并停在屏幕上直到点「知道了」。
- 撤掉通知：`{"clear": true, "tag"}`。

通知以独立身份「Claude Code」发出，首次运行时写入 `HKCU:\Software\Classes\AppUserModelId\ClaudeCode.Notify`。文件必须带 UTF-8 BOM，否则 5.1 会把中文读成乱码；`sync.py` 写入 `.ps1` 时会自动加上 BOM。

下面的命令在 Windows PowerShell 里执行。

1. 确认文件带 BOM，前三个字节应为 `239 187 191`。

   ```powershell
   $ps1 = "$env:USERPROFILE\.claude\hooks\cc_notify_toast.ps1"
   [IO.File]::ReadAllBytes($ps1)[0..2]
   ```

2. 弹一条测试 toast，应看到标题为「测试 · cc_notify」的通知。

   ```powershell
   $json = '{"title":"测试 · cc_notify","lines":["本机 · 手动测试","看到这条说明 toast 正常"],"tag":"manual-test","sound":false,"persist":true}'
   $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File $ps1 -Payload $b64
   ```

3. 撤掉这条测试 toast。

   ```powershell
   $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('{"clear":true,"tag":"manual-test"}'))
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File $ps1 -Payload $b64
   ```

4. 没弹出时查日志，并到「设置 → 系统 → 通知」里确认「Claude Code」的通知开着。

   ```powershell
   Get-Content "$env:USERPROFILE\.claude\state\cc-notify\cc_notify.log" -Tail 20
   ```

## 关闭原生 Toast 动画（与常见复发原因）

Windows 原生 Toast XML 没有动画开关，滑入/滑出动画由 `ShellExperienceHost` 读取 `UISettings.AnimationsEnabled`（绑定 `SPI_GETCLIENTAREAANIMATION`，即 `HKCU\Control Panel\Desktop\UserPreferencesMask` 第 5 字节 `0x02` 位）。

- **不要通过「设置 → 辅助功能 → 视觉效果 → 动画效果」操作**：关闭总开关会连带把窗口最小化（`MinAnimate`）等 6 个传统动画一起关掉；反之，只关 `ClientAreaAnimation` 后该总开关也会显示为“关闭”，若之后误把它点回“开启”，会一次性把全部动画位还原，导致 Toast 动画复发。
- **只关闭 `ClientAreaAnimation`**（保留 `MinAnimate=1`、任务栏等传统动画）：

  ```powershell
  Add-Type 'using System; using System.Runtime.InteropServices; public class S { [DllImport("user32.dll")] public static extern bool SystemParametersInfo(uint a, uint b, IntPtr c, uint d); }'
  [S]::SystemParametersInfo(0x1043, 0, [IntPtr]::Zero, 0x03)
  ```

- **验证生效**（输出应为 `False`）：

  ```powershell
  [void][Windows.UI.ViewManagement.UISettings, Windows.UI.ViewManagement, ContentType = WindowsRuntime]
  (New-Object Windows.UI.ViewManagement.UISettings).AnimationsEnabled
  ```

- 如需完全不改动任何系统动画，可将 `cc_notify.json` 中的 `"toast_backend"` 改为 `"popup"`。
