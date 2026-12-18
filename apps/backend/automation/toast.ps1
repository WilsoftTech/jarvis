# Shows one Windows toast. Title and text arrive as JSON on stdin, never on the command line.
$ErrorActionPreference = 'Stop'
try {
    $request = [Console]::In.ReadLine() | ConvertFrom-Json
    $title = [string]$request.title
    $text = [string]$request.text
    if ($title.Length -lt 1 -or $title.Length -gt 60 -or $text.Length -lt 1 -or $text.Length -gt 400) {
        throw 'invalid'
    }
    $null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
    $null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
    $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(
        [Windows.UI.Notifications.ToastTemplateType]::ToastText02)
    $nodes = $template.GetElementsByTagName('text')
    $null = $nodes.Item(0).AppendChild($template.CreateTextNode('JARVIS ' + [char]0x00B7 + ' ' + $title))
    $null = $nodes.Item(1).AppendChild($template.CreateTextNode($text))
    $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
    $toast.ExpirationTime = [DateTimeOffset]::Now.AddHours(1)
    # Windows PowerShell's registered application identity. JARVIS registers none of its own.
    $app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show($toast)
    [Console]::Out.WriteLine('{"shown":true}')
} catch {
    [Console]::Out.WriteLine('{"shown":false}')
    exit 1
}
