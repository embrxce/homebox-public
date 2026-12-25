# Ежечасная проверка: если Claude desktop не запущен — запустить.
# Ничего не закрывает и не убивает. Запускается задачей Claude-Keepalive через run-hidden.vbs.
$log = Join-Path $env:LOCALAPPDATA 'homebox\keepalive.log'
$running = Get-Process -Name Claude -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -like '*\WindowsApps\Claude_*' }
if (-not $running) {
    Start-Process explorer.exe 'shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude'
    try { Add-Content -Path $log -Value ("{0} Claude не был запущен — запустил" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')) -Encoding UTF8 } catch {}
}
exit 0
