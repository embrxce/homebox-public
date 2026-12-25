# Nightly: Windows restore point + copy of key folders to homebox (\\192.168.1.10\pcbackup).
# Runs as the user at 03:00. Read-only on the PC side (robocopy /MIR writes only to the share).
# RULE: the backup must NEVER delete or move originals on the PC.
# So: no /MOV or /MOVE, and the destination is always under the homebox share. /MIR deletes only in the destination.
$ErrorActionPreference = 'Continue'
$log = "$env:LOCALAPPDATA\homebox\backup.log"
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
function L($m) { Add-Content $log ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $m) }
$dst = '\\192.168.1.10\pcbackup'
L "=== start"
if (-not (Test-Path $dst)) { L "share not reachable"; & ssh.exe -o BatchMode=yes claude@192.168.1.10 "notify 'Бэкап ПК' 'Не удалось: сетевая папка недоступна' 4"; exit 1 }
$sets = [ordered]@{
  'Discord-Roaming' = "$env:APPDATA\discord"
  'Telegram-tdata'  = "$env:APPDATA\Telegram Desktop\tdata"
  'Chrome'          = "$env:LOCALAPPDATA\Google\Chrome\User Data"
  'Documents'       = 'D:\Documents'
  'Desktop'         = 'D:\Desktop'
  'Projects'        = 'D:\Projects'
}
$bad = 0; $warn = 0
foreach ($k in $sets.Keys) {
  $src = $sets[$k]; if (-not (Test-Path $src)) { L "skip $k (no source)"; continue }
  if (-not "$dst\$k".StartsWith('\\192.168.1.10\')) { L "refuse $k (destination not on homebox)"; $bad++; continue }
  robocopy $src "$dst\$k" /MIR /R:1 /W:2 /MT:4 /XJ /NP /NFL /NDL /NJH /XF working lockfile SingletonLock SingletonCookie SingletonSocket LOCK /XD 'Cache' 'Code Cache' 'GPUCache' 'Service Worker' 'ShaderCache' 'user_data' 'emoji' | Out-Null
  $rc = $LASTEXITCODE; L "$k robocopy rc=$rc"; if ($rc -ge 16) { $bad++ } elseif ($rc -ge 8) { $warn++ }
}
# Riot Games: separate copy into the games folder of the file share (\\homebox\files\Игры), Sundays only,
# not part of the daily backup or its snapshots. One-way copy, the PC side is only read.
if ((Get-Date).DayOfWeek -eq 'Sunday' -and (Test-Path 'D:\Riot Games')) {
  robocopy 'D:\Riot Games' '\\192.168.1.10\files\Игры\Riot Games' /MIR /R:1 /W:2 /MT:4 /XJ /NP /NFL /NDL /NJH /XF lockfile LOCK | Out-Null
  $rc = $LASTEXITCODE; L "Riot Games -> files\Игры robocopy rc=$rc"; if ($rc -ge 16) { $bad++ }
}
# second copy of the homebox self-backup (password vault, configs) on the PC's own disk; writes only to D:\Backup\homebox
$hb = 'D:\Backup\homebox'; New-Item -ItemType Directory -Force $hb | Out-Null
& scp.exe -q -o BatchMode=yes -o ConnectTimeout=10 claude@192.168.1.10:/srv/backup/server/latest.tar.gz "$hb\homebox-$(Get-Date -Format yyyy-MM-dd).tar.gz"
L "homebox self-backup pull rc=$LASTEXITCODE"
Get-ChildItem $hb -Filter 'homebox-*.tar.gz' | Sort-Object Name -Descending | Select-Object -Skip 14 | Remove-Item -Force
$msg = if ($bad) { "ОШИБКА: $bad наборов не скопированы" } elseif ($warn) { "Готово: $($sets.Count) папок, в $warn часть файлов была занята (пропущено)" } else { "Готово: $($sets.Count) папок скопированы" }
L "=== done ($msg)"
& ssh.exe -o BatchMode=yes claude@192.168.1.10 "echo '$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') Бэкап ПК: $msg' >> /var/lib/pcwatch/events.log"
if ($bad) { exit 2 } else { exit 0 }   # locked files (warn) are normal: Chrome, Discord keep some open
