$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$pio = Join-Path $env:USERPROFILE ".platformio\penv\Scripts\pio.exe"
$gadget = Join-Path $root "gadget"
$output = & $pio run -e sticks3 -d $gadget 2>&1 | Out-String
$ok = $LASTEXITCODE -eq 0
($output -split "`r?`n") | Select-Object -Last 12
if ($ok) { "BUILD PASS" } else { "BUILD FAIL" }
