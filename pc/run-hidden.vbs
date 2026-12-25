' Runs a PowerShell script with no window at all (no console flash).
' Returns the PowerShell exit code so Task Scheduler shows real failures.
Set sh = CreateObject("WScript.Shell")
rc = sh.Run("powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ & WScript.Arguments(0) & """", 0, True)
WScript.Quit rc
