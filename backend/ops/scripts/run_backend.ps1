param([int]$Port=8000)
$ErrorActionPreference='Stop'; $root=(Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path; Set-Location $root
if(-not (Test-Path '.env')){Copy-Item '.env.example' '.env'}
python -m uvicorn backend.app.main:app --host 0.0.0.0 --port $Port

