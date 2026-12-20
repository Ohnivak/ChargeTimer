# Creates Desktop and Start Menu shortcuts for ChargeTimer.exe in this folder. Right-click > Run with PowerShell.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath("Desktop"), (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"))) {
  $lnk = $ws.CreateShortcut((Join-Path $dir "ChargeTimer.lnk"))
  $lnk.TargetPath = Join-Path $here "ChargeTimer.exe"
  $lnk.WorkingDirectory = $here
  $lnk.Save()
}
Write-Host "Shortcuts created on your Desktop and in the Start menu. Keep this folder where it is."
