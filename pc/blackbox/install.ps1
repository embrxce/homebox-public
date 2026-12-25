# Чёрный ящик: установка службы на домашний ПК. Нужны права администратора.
#   install.ps1 -Config <файл blackbox.ini>   собрать из исходника и поставить (или обновить)
#   install.ps1 -Remove                       убрать полностью
# blackbox.ini: host=<адрес homebox в Tailscale>, port=8103, token=<из ~/.config/blackbox.json на homebox>. В git он не попадает.
param([string]$Config, [switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'HomeboxBlackbox'; $dir = Join-Path $env:ProgramData 'homebox-blackbox'

$old = Get-Service $name -ErrorAction SilentlyContinue
if ($old) { Stop-Service $name -Force; $old.WaitForStatus('Stopped', '00:00:30') }
if ($Remove) {
  if ($old) { & sc.exe delete $name | Out-Null }
  if (Test-Path $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }
  'Чёрный ящик убран'; return
}

New-Item -ItemType Directory -Force $dir | Out-Null
# Папку видят только система и администраторы: служба работает с правами SYSTEM, подменить её файл обычная программа не должна.
& icacls.exe $dir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE) { throw 'Не удалось закрыть папку' }
if ($Config) { Copy-Item -LiteralPath $Config (Join-Path $dir 'blackbox.ini') -Force }
if (-not (Test-Path (Join-Path $dir 'blackbox.ini'))) { throw 'Нужен -Config' }
$exe = Join-Path $dir 'blackbox.exe'
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /optimize /platform:x64 /r:System.ServiceProcess.dll "/out:$exe" (Join-Path $PSScriptRoot 'blackbox.cs')
if ($LASTEXITCODE) { throw 'Сборка не удалась' }

if (-not $old) {
  New-Service -Name $name -BinaryPathName ('"{0}" "{1}"' -f $exe, $dir) -DisplayName 'Чёрный ящик homebox' -StartupType Automatic -Description 'Пишет на homebox, что происходило перед внезапной перезагрузкой' | Out-Null
  # Упала: поднять через 5 секунд, потом через 30. Счётчик сбрасывается раз в сутки.
  & sc.exe failure $name reset= 86400 actions= restart/5000/restart/30000/restart/300000 | Out-Null
}
Start-Service $name
Get-Service $name | Select-Object Name, Status, StartType
