# Gaming PC -> homebox status report (every 5 min, user context). No file names, only health numbers.
$ErrorActionPreference = 'SilentlyContinue'
$os = Get-CimInstance Win32_OperatingSystem
$since = (Get-Date).AddMinutes(-6)
$bsod = @(Get-WinEvent -FilterHashtable @{LogName='System'; Id=1001; ProviderName='Microsoft-Windows-WER-SystemErrorReporting'; StartTime=$since}).Count
$unexpected = @(Get-WinEvent -FilterHashtable @{LogName='System'; Id=41; StartTime=$since}).Count
$whea = @(Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Microsoft-Windows-WHEA-Logger'; StartTime=$since}).Count
$gpu = $null; $smi = 'C:\Windows\System32\nvidia-smi.exe'
if (Test-Path $smi) { $gpu = (& $smi --query-gpu=temperature.gpu,utilization.gpu,power.draw --format=csv,noheader,nounits) -join '' }
$disks = Get-PhysicalDisk | ForEach-Object { $r = $_ | Get-StorageReliabilityCounter; [ordered]@{ name = $_.FriendlyName; health = "$($_.HealthStatus)"; temp = $r.Temperature; readErr = $r.ReadErrorsTotal; hours = $r.PowerOnHours } }
$s = [ordered]@{
  time = (Get-Date).ToString('s'); uptimeMin = [int]((Get-Date) - $os.LastBootUpTime).TotalMinutes
  cpu = [int](Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average
  ramFreeMB = [int]($os.FreePhysicalMemory / 1KB)
  cFreeGB = [math]::Round((Get-PSDrive C).Free / 1GB, 1); dFreeGB = [math]::Round((Get-PSDrive D).Free / 1GB, 1)
  bsodNew = $bsod; unexpectedShutdownNew = $unexpected; wheaNew = $whea; gpu = $gpu; disks = $disks
  discord = [bool](Get-Process Discord)
  valorant = [bool](Get-Process 'VALORANT-Win64-Shipping')
}
$f = "$env:LOCALAPPDATA\homebox\pc-status.json"
New-Item -ItemType Directory -Force (Split-Path $f) | Out-Null
$s | ConvertTo-Json -Depth 4 -Compress | Set-Content $f -Encoding utf8
& scp.exe -q -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 $f claude@192.168.1.10:/var/lib/pcwatch/status.json 2>$null
