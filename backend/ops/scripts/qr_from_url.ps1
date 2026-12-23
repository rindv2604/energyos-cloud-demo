param([Parameter(Mandatory=$true)][string]$Url,[string]$Output='frontend/qr/qr_https.png')
$ErrorActionPreference='Stop'
if($Url -notmatch '^https://') { throw 'QR public phải dùng URL HTTPS (Quick Tunnel), không dùng http:// hoặc MQTT.' }
$root=(Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$outputPath=[IO.Path]::GetFullPath((Join-Path $root $Output))
$outputDir=Split-Path -Parent $outputPath
New-Item -ItemType Directory -Path $outputDir -Force | Out-Null
python -c "import qrcode" 2>$null
if($LASTEXITCODE -ne 0) { throw 'Thiếu package qrcode. Chạy: python -m pip install qrcode[pil]' }
python -c "import sys,qrcode; qrcode.make(sys.argv[1]).save(sys.argv[2])" $Url $outputPath
if($LASTEXITCODE -ne 0) { throw 'Không tạo được QR.' }
Write-Host "Đã tạo $outputPath cho URL HTTPS: $Url"

