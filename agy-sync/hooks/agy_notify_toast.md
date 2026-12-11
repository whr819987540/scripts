# Antigravity CLI Windows Toast 子进程手动测试步骤

`agy_notify_toast.ps1` 由 `agy_notify.py` 在 Windows 上以 `powershell.exe -File agy_notify_toast.ps1 -Payload <base64>` 启动，使用 PowerShell 5.1 自带 WinRT 弹原生 Toast，以独立身份「Antigravity CLI」（AUMID `Antigravity.Notify`）发出。文件须带 UTF-8 BOM，`sync.py` 写入时会自动补上。

下面的命令在 Windows PowerShell 里执行。

1. 确认文件带 UTF-8 BOM（前三个字节应为 `239 187 191`）。

   ```powershell
   $ps1 = "$env:USERPROFILE\.gemini\antigravity-cli\hooks\agy_notify_toast.ps1"
   [IO.File]::ReadAllBytes($ps1)[0..2]
   ```

2. 弹一条静音测试 Toast。

   ```powershell
   $json = '{"title":"测试 · agy_notify","lines":["本机 · 手动测试","看到这条说明 toast 正常"],"tag":"manual-test","sound":false,"persist":true}'
   $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File $ps1 -Payload $b64
   ```

3. 撤掉测试 Toast。

   ```powershell
   $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('{"clear":true,"tag":"manual-test"}'))
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File $ps1 -Payload $b64
   ```

4. 未弹出时查看日志，并到 Windows「设置 → 系统 → 通知」确认「Antigravity CLI」通知开关已开启：

   ```powershell
   Get-Content "$env:USERPROFILE\.gemini\state\agy-notify\agy_notify.log" -Tail 20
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

- 如需完全不改动任何系统动画，可将 `agy_notify.json` 中的 `"toast_backend"` 改为 `"popup"`。
