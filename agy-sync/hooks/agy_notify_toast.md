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
