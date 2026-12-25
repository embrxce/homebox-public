# Копирует новые клипы и скриншоты Valorant (NVIDIA App) на homebox. Только ПК -> сервер, раз в 20 минут.
# Исходная папка лишь читается: нет ни /MIR, ни /MOV, скопированное раньше не перезаписывается, на ПК ничего не удаляется.
# Во время игры не копирует, чтобы не занимать Wi-Fi. Файлы больше 500 МБ ждут ночи (04:00-08:00).
$src = 'D:\Videos\NVIDIA\Valorant'
$share = '\\192.168.1.10\files'
$dst = "$share\Клипы Valorant"
$part = "$dst\.part"
$games = 'VALORANT-Win64-Shipping', 'FPSAimTrainer-Win64-Shipping'
$log = 'D:\homebox\logs\clip-sync.log'
function L($m) { New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null; Add-Content -LiteralPath $log -Encoding UTF8 ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $m) }
function Playing { [bool](Get-Process -Name $games -ErrorAction SilentlyContinue) }

# У оборванной записи нет оглавления (moov), она нигде не откроется. Читаются только заголовки блоков, по 16 байт.
function Playable($path) {
    $s = [IO.File]::Open($path, 'Open', 'Read', 'ReadWrite')
    try {
        $b = New-Object byte[] 16; $at = [long]0
        while ($at + 8 -le $s.Length) {
            $null = $s.Seek($at, 'Begin'); $null = $s.Read($b, 0, 16)
            if ([Text.Encoding]::ASCII.GetString($b, 4, 4) -eq 'moov') { return $true }
            $size = [long]0; $from, $to = 0, 3
            if ($b[0] -eq 0 -and $b[1] -eq 0 -and $b[2] -eq 0 -and $b[3] -eq 1) { $from, $to = 8, 15 }     # длинный блок, размер в 8 байтах
            foreach ($i in $from..$to) { $size = $size * 256 + $b[$i] }
            if ($size -lt 8) { return $false }
            $at += $size
        }
        return $false
    } finally { $s.Dispose() }
}

if (-not (Test-Path -LiteralPath $src) -or (Playing)) { exit 0 }
if (-not (Test-Path -LiteralPath $share)) { L 'папка на сервере недоступна'; exit 1 }
New-Item -ItemType Directory -Force -Path $part | Out-Null
$night = ((Get-Date).Hour -ge 4 -and (Get-Date).Hour -lt 8)
$types = '.mp4', '.mkv', '.png', '.jpg'
$bad = 0
foreach ($f in Get-ChildItem -LiteralPath $src -File -Recurse | Where-Object { $types -contains $_.Extension.ToLower() } | Sort-Object LastWriteTime) {
    $end = Join-Path $dst $f.Name
    if (Test-Path -LiteralPath $end) { continue }
    if ($f.LastWriteTime -gt (Get-Date).AddMinutes(-5)) { continue }          # запись может ещё идти
    if ($f.Length -gt 500MB -and -not $night) { continue }
    if ($f.Extension -eq '.mp4' -and -not (Playable $f.FullName)) { continue }
    # Отдельный процесс, чтобы прервать копию, если началась игра. /Z продолжит её с того же места.
    # /IPG:20 держит скорость около 0,8 МБ/с, 5 ГБ идут два часа, поэтому лимит задачи 6 часов: через Wi-Fi сервера идёт DNS всей квартиры, забивать его нельзя.
    $a = '"{0}" "{1}" "{2}" /Z /IPG:20 /R:1 /W:5 /NP /NJH /NJS /NDL /NFL' -f $f.DirectoryName, $part, $f.Name
    $p = Start-Process robocopy.exe -ArgumentList $a -WindowStyle Hidden -PassThru
    $null = $p.Handle                                                         # без этого ExitCode пустой
    while (-not $p.WaitForExit(5000)) { if (Playing) { $p.Kill(); L "игра началась, $($f.Name) докопирую потом"; exit 0 } }
    $got = Get-Item -LiteralPath (Join-Path $part $f.Name) -ErrorAction SilentlyContinue
    if ($p.ExitCode -lt 8 -and $got -and $got.Length -eq $f.Length) {
        Move-Item -LiteralPath $got.FullName -Destination $end                # на сервере, из .part в готовые
        L "скопирован $($f.Name), $([math]::Round($f.Length / 1MB)) МБ"
    } else { L "ошибка robocopy $($p.ExitCode): $($f.Name)"; $bad++ }
}
if ($bad) { exit 1 } else { exit 0 }
