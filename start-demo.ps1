param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$desktop = "$env:LOCALAPPDATA\Programs\DockerDesktop"
if (!(Test-Path "$desktop\Docker Desktop.exe")) { $desktop = "$env:ProgramFiles\Docker\Docker" }
$env:Path = "$desktop\resources\bin;$env:Path"
if (!(Test-Path '.venv\Scripts\pythonw.exe')) { throw 'Install the Python environment using README.md first.' }
if (!(Get-Command docker.exe -ErrorAction SilentlyContinue)) { throw 'Install Docker Desktop first.' }
function Invoke-NewsCompose {
    & docker.exe compose @args
    if ($LASTEXITCODE -ne 0) { throw 'Docker Compose failed. Check Docker Desktop, then retry.' }
}
function Test-NewsService {
    try { return (Invoke-RestMethod 'http://127.0.0.1:8012/health' -TimeoutSec 3).service -eq 'AI News Live' }
    catch { return $false }
}
if (!(Get-Process 'Docker Desktop' -ErrorAction SilentlyContinue)) {
    Start-Process -FilePath "$desktop\Docker Desktop.exe" -WindowStyle Hidden
}
for ($i=0; $i -lt 90; $i++) {
    $ErrorActionPreference = 'Continue'
    & docker.exe info --format '{{.ServerVersion}}' 2>$null
    $ErrorActionPreference = 'Stop'
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 2
}
if ($LASTEXITCODE -ne 0) { throw 'Open Docker Desktop and finish setup, then try again.' }
New-Item -ItemType Directory -Force -Path state | Out-Null
if (!(Test-NewsService)) {
    $python = (Resolve-Path '.venv\Scripts\pythonw.exe').Path
    $service = Start-Process -FilePath $python -WorkingDirectory $PSScriptRoot -ArgumentList '-B demo.py' -WindowStyle Hidden -PassThru
    for ($i=0; $i -lt 20; $i++) {
        if (Test-NewsService) { break }
        Start-Sleep -Seconds 1
    }
    if (!(Test-NewsService)) { throw 'News worker failed. See state\worker-errors.log.' }
    Set-Content state\demo.pid -Value $service.Id
}
$volume = & docker.exe volume ls --filter name=^ai-news_editor$ --format '{{.Name}}'
if (!$volume -or !(Test-Path state\live-imported)) {
    Write-Host 'Setting up the private n8n editor for the first time...'
    Invoke-NewsCompose run --rm --no-deps n8n import:workflow --input=/imports/live.json
    Set-Content state\live-imported -Value 'AiNewsLiveDemo01'
}
Invoke-NewsCompose up -d n8n
for ($i=0; $i -lt 90; $i++) {
    try {
        $ok = Invoke-RestMethod 'http://127.0.0.1:5682/healthz/readiness' -TimeoutSec 3
        if ($ok.status -eq 'ok') { break }
    } catch {}
    Start-Sleep -Seconds 2
}
if ($ok.status -ne 'ok') { throw 'The n8n editor is not ready. Open Docker Desktop and inspect ai-news.' }
Invoke-NewsCompose exec -T n8n node -e "fetch('http://host.docker.internal:8012/health').then(async r=>{if((await r.json()).service!=='AI News Live')process.exit(1)})"
$url = 'http://localhost:5682/workflow/AiNewsLiveDemo01'
Write-Host "Ready. $url"
if (!$NoBrowser) { Start-Process $url }
