# Creates Desktop and Start Menu shortcuts for ChargeTimer with its icon. Run: right-click > Run with PowerShell
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath("Desktop"), (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"))) {
  $lnk = $ws.CreateShortcut((Join-Path $dir "ChargeTimer.lnk"))
  $lnk.TargetPath = Join-Path $here "run-windows.bat"
  $lnk.WorkingDirectory = $here
  $lnk.IconLocation = (Join-Path $here "chargetimer\assets\chargetimer.ico")
  $lnk.WindowStyle = 7
  $lnk.Save()
}
Write-Host "Shortcuts created on your Desktop and in the Start menu. Right-click the running app's taskbar icon to pin it."
