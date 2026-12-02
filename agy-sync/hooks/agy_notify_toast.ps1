# agy_notify.py 的 toast 子进程。用 Windows PowerShell 5.1 自带的 WinRT 弹通知，不依赖 BurntToast。
# 参数是 base64(UTF-8 JSON) {title, lines[], tag, sound, persist}，失败只写日志。
# 通知以独立身份 "Antigravity CLI"（AUMID Antigravity.Notify）发出。

param([Parameter(Mandatory = $true)][string]$Payload)

$log = Join-Path $env:USERPROFILE '.gemini\state\agy-notify\agy_notify.log'
$app = 'Antigravity.Notify'
try {
    $p = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Payload)) | ConvertFrom-Json
    $key = "HKCU:\Software\Classes\AppUserModelId\$app"
    if ((Get-ItemProperty $key -ErrorAction SilentlyContinue).DisplayName -ne 'Antigravity CLI') {
        New-Item $key -Force | Out-Null
        Set-ItemProperty $key DisplayName 'Antigravity CLI'
    }
    [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
    [void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]

    # {clear, tag}：回到会话后撤掉屏幕与通知中心里的旧通知
    if ($p.clear) {
        [Windows.UI.Notifications.ToastNotificationManager]::History.Remove([string]$p.tag, 'antigravity-cli', $app)
        exit 0
    }

    $texts = (@($p.title) + @($p.lines) | Where-Object { $_ } | Select-Object -First 3 |
        ForEach-Object { '<text>' + [Security.SecurityElement]::Escape([string]$_) + '</text>' }) -join ''
    $audio = if ($p.sound) { '<audio src="ms-winsoundevent:Notification.Reminder"/>' } else { '<audio silent="true"/>' }
    $scenario, $actions = '', ''
    if ($p.persist) {
        $scenario = ' scenario="reminder"'
        $actions = '<actions><action content="知道了" arguments="dismiss" activationType="system"/></actions>'
    }
    $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
    $xml.LoadXml("<toast$scenario><visual><binding template=`"ToastGeneric`">$texts</binding></visual>$actions$audio</toast>")

    $toast = New-Object Windows.UI.Notifications.ToastNotification $xml
    $toast.Tag = [string]$p.tag
    $toast.Group = 'antigravity-cli'
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show($toast)
}
catch {
    $dir = Split-Path -Parent $log
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    "$(Get-Date -Format s) toast: $($_.Exception.Message)" | Add-Content -LiteralPath $log -Encoding utf8
}
