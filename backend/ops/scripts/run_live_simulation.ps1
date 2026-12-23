param([ValidateSet('realistic','demo')][string]$Profile='realistic',[int]$Interval=5,[int]$Seconds=0)
$ErrorActionPreference='Stop'; $root=(Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path; Set-Location $root
Write-Host 'Đảm bảo Mosquitto đang chạy: docker compose up -d mqtt'
python -m backend.simulator.live_mqtt --profile $Profile --interval $Interval --seconds $Seconds
