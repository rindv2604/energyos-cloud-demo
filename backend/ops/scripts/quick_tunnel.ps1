param([int]$Port=8000,[string]$BindHost='127.0.0.1',[string]$UrlFile='frontend/qr/public_url.txt')
$ErrorActionPreference='Stop'
$cloudflared=Get-Command cloudflared -ErrorAction SilentlyContinue
if(-not $cloudflared){throw 'Chưa tìm thấy cloudflared trong PATH. Cài Cloudflare Tunnel trước.'}
$root=(Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$origin="http://${BindHost}:$Port"
$urlPath=[IO.Path]::GetFullPath((Join-Path $root $UrlFile))
Write-Host "Dashboard origin: $origin"
Write-Host 'Đang mở Quick Tunnel; giữ cửa sổ này chạy cùng backend.'
Write-Host 'Khi cloudflared in URL trycloudflare.com, URL sẽ được ghi vào frontend/qr/public_url.txt để tạo QR.'
& {
    # Windows PowerShell 5.1 can treat redirected native stderr as errors.
    $ErrorActionPreference='Continue'
    & $cloudflared.Source tunnel --no-autoupdate --url $origin 2>&1
} | ForEach-Object {
    $line=$_.ToString()
    Write-Host $line
    if($line -match 'https://[a-z0-9-]+\.trycloudflare\.com') {
        Set-Content -LiteralPath $urlPath -Value $Matches[0] -Encoding utf8
        Write-Host "Quick Tunnel URL: $($Matches[0])"
        Write-Host "Tạo QR bằng: .\backend\ops\scripts\qr_from_url.ps1 -Url '$($Matches[0])'"
    }
}
if($LASTEXITCODE -ne 0){throw "cloudflared exited with code $LASTEXITCODE."}

