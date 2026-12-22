# Tao / sua loi tat cua tool tren Desktop va trong Start Menu (de tim kiem
# cua Windows thay duoc). Chay_WebAppWindows.bat goi moi lan mo tool.
# Chi cho tai khoan Windows hien tai, khong can quyen admin.
# File nay co y chi dung chu khong dau de PowerShell 5.1 doc dung.
# HT_SHORTCUT_DIRS (cach nhau boi ;) chi dung khi thu.
$ErrorActionPreference = 'Stop'
$name = 'AI Automation.lnk'
$root = Split-Path $PSScriptRoot -Parent
$bat = Join-Path $root 'Chay_WebAppWindows.bat'
$icon = Join-Path $root 'app\logo.ico'
if ($env:HT_SHORTCUT_DIRS) {
  $dirs = $env:HT_SHORTCUT_DIRS.Split(';')
} else {
  $dirs = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
}

foreach ($dir in $dirs) {
  if (-not $dir) { continue }
  try {
    # dung Shell.Application: WScript.Shell hong khi duong dan co tieng Viet
    $path = Join-Path $dir $name
    $new = -not (Test-Path -LiteralPath $path)
    if ($new) { [IO.File]::WriteAllBytes($path, (New-Object byte[] 0)) }
    try {
      $link = (New-Object -ComObject Shell.Application).NameSpace($dir).ParseName($name).GetLink
      if (-not $new -and $link.Path -eq $bat -and $link.WorkingDirectory -eq $root) { continue }
      $link.Path = $bat
      $link.WorkingDirectory = $root
      $link.SetIconLocation($icon, 0)
      $link.Description = 'AI Automation: AI viet bai, lam video, dang WordPress va Facebook'
      $link.Save()
    } catch {
      if ($new) { Remove-Item -LiteralPath $path -Force -Confirm:$false }
      throw
    }
    Write-Host "Da tao loi tat: $path"
  } catch {
    # loi tat hong khong duoc chan viec mo tool
    Write-Host "Chua tao duoc loi tat trong ${dir}: $($_.Exception.Message)"
  }
}
exit 0
