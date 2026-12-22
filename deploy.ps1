# Puts ProductPilot online on Render's free plan (values come from .env).
# Run again to update the online app after a git push:
#   powershell -ExecutionPolicy Bypass -File .\deploy.ps1
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = "Tls12"
$Api = "https://api.render.com/v1"
$Name = "productpilot-ai"
$Repo = "https://github.com/Blackpanther63/ProductPilot-An-Ai-autonomous-product-manager"

function Stop-Deploy($Text) { Write-Host "STOPPED: $Text" -ForegroundColor Red; exit 1 }

function Read-Secret($Text) {
    (New-Object Net.NetworkCredential("", (Read-Host $Text -AsSecureString))).Password.Trim()
}

function Render($Method, $Path, $Body) {
    $call = @{ Method = $Method; Uri = "$Api$Path"; Headers = @{ Authorization = "Bearer $Key" } }
    if ($Body) {
        $call.Body = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json $Body -Depth 9))
        $call.ContentType = "application/json"
    }
    try { Invoke-RestMethod @call } catch {
        $why = "$($_.Exception.Message) $($_.ErrorDetails.Message)"
        if ($why -match "402") { $why = "Render asks for a payment card. Nothing was created." }
        Stop-Deploy $why
    }
}

if (-not (Test-Path .env)) { Stop-Deploy ".env not found. Open the terminal in the project folder." }
$envFile = @{}
foreach ($line in Get-Content .env -Encoding UTF8) {
    if ($line -match '^\s*(\w+)\s*=\s*(.*)$') {
        $k = $Matches[1]; $v = $Matches[2].Trim()
        if ($v -match '^"([^"]*)"' -or $v -match "^'([^']*)'") { $v = $Matches[1] }
        else { $v = ($v -replace '(^|\s+)#.*$', '').Trim() }
        $envFile[$k] = $v
    }
}
$send = @{ NOTIFY_ENABLED = "false" }  # email ports are blocked on the free plan
foreach ($k in "MONGO_URL MONGO_DB GROQ_API_KEY JIRA_BASE_URL JIRA_EMAIL JIRA_API_TOKEN JIRA_PROJECT_KEY".Split()) {
    if (-not $envFile[$k]) { Stop-Deploy "$k is empty in .env" }
    $send[$k] = $envFile[$k]
}
foreach ($k in "GROQ_MODEL JIRA_PROJECT_PER_PRD JIRA_SPRINT_DAYS JIRA_SPRINT_AUTO_START JIRA_SPRINT_PRIORITIES AUTO_ASSIGN_STORIES".Split()) {
    if ($envFile[$k]) { $send[$k] = $envFile[$k] }
}

$Key = Read-Secret "Paste the Render API key, then Enter"
$owner = @(Render GET "/owners?limit=20" | ForEach-Object { $_ })[0].owner
$service = @(Render GET "/services?name=$Name&limit=20" | ForEach-Object { $_ } | Where-Object { $_.service.name -eq $Name })[0].service
$pass = Read-Secret "Website password, 8+ characters (Enter = keep the old one)"
if ($pass.Length -ge 8) { $send.APP_PASSWORD = $pass }
elseif ($pass -or -not $service) { Stop-Deploy "The password needs 8 or more characters." }

if ($service) {
    foreach ($k in $send.Keys) { $null = Render PUT "/services/$($service.id)/env-vars/$k" @{ value = $send[$k] } }
    $deployId = (Render POST "/services/$($service.id)/deploys" @{ clearCache = "do_not_clear" }).id
} else {
    $made = Render POST "/services" @{
        type = "web_service"; name = $Name; ownerId = $owner.id; repo = $Repo; branch = "main"; autoDeploy = "yes"
        envVars = @($send.Keys | ForEach-Object { @{ key = $_; value = $send[$_] } })
        serviceDetails = @{
            runtime = "python"; plan = "free"; region = "singapore"; healthCheckPath = "/_stcore/health"
            envSpecificDetails = @{ buildCommand = "uv sync --frozen --no-dev"; startCommand = "uv run --no-sync python start_online.py" }
        }
    }
    $service = $made.service; $deployId = $made.deployId
}

Write-Host "Building, this takes a few minutes. Keep this window open."
do {
    Start-Sleep 15
    $status = (Render GET "/services/$($service.id)/deploys/$deployId").status
    Write-Host "  $status"
} until ($status -match "live|failed|canceled|deactivated")
if ($status -ne "live") { Stop-Deploy "Logs: $($service.dashboardUrl)" }
Write-Host "LIVE: $($service.serviceDetails.url)" -ForegroundColor Green
