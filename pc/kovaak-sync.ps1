# Копирует новые результаты KovaaK's на homebox (раз в 15 минут). Только ПК -> сервер.
# Папка игры лишь читается: нет ни /MIR, ни /MOV, а уже скопированные файлы не перезаписываются.
$src = 'D:\games\steam\steamapps\common\FPSAimTrainer\FPSAimTrainer\stats'
$dst = '\\192.168.1.10\pcbackup\KovaaK'
if (-not (Test-Path $src)) { exit 0 }
& robocopy.exe $src $dst '*Stats.csv' /XC /XN /XO /R:1 /W:5 /NP /NJH /NDL /NFL | Out-Null
$rc = $LASTEXITCODE
# Записи мыши от aimrec.exe. Недописанные *.part не берём.
$log = 'D:\homebox\aimrec\log'
if (Test-Path $log) {
    & robocopy.exe $log "$dst\mouse" '*.aim.gz' /XC /XN /XO /R:1 /W:5 /NP /NJH /NDL /NFL | Out-Null
    if ($LASTEXITCODE -gt $rc) { $rc = $LASTEXITCODE }
}
# Повторы Valorant, скачанные в клиенте. Игру не трогаем: файл только читается, на сервере появляется под своим именем лишь целиком.
$demos = Join-Path $env:LOCALAPPDATA 'VALORANT\Saved\Demos'
$to = '\\192.168.1.10\pcbackup\ValorantReplays'
if ((Test-Path $demos) -and (Test-Path $to)) {
    foreach ($f in Get-ChildItem $demos -Filter *.vrf -File | Where-Object { $_.LastWriteTime -lt (Get-Date).AddMinutes(-3) }) {
        $end = Join-Path $to $f.Name
        if (Test-Path $end) { continue }
        try { Copy-Item $f.FullName "$end.part" -Force -ErrorAction Stop; Move-Item "$end.part" $end -ErrorAction Stop } catch { $rc = 8 }
    }
}
if ($rc -ge 8) { exit $rc } else { exit 0 }
