$ErrorActionPreference='Stop'; $root=(Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path; Set-Location $root
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if(-not (Test-Path '.env')){Copy-Item '.env.example' '.env'}
Write-Host 'Installation complete. Use .\.venv\Scripts\Activate.ps1 to activate.'

