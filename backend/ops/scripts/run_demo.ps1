param([switch]$Train)
$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
Set-Location $root
if($Train){ python -m ai.train_legacy }
python -m backend.simulator.run_demo

