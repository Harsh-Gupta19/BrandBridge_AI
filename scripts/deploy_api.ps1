<#
Build the API image locally, push it to ACR, switch the App Service to it and check it. If the
new image does not become healthy, switch back to the image that was running before.

  .\scripts\deploy_api.ps1 [-Tag TAG] [-HealthMinutes 8] [-ExpectPath /api/v1/...] [-SkipBuild]
                           [-LogWaitMinutes 3] [-DryRun]
  .\scripts\deploy_api.ps1 -LogsOnly [-ExpectPath /api/v1/...] [-LogsSinceUtc 2026-11-27T15:09:37Z]

-Tag            image tag; default <yyyy-MM-dd>-<short commit of HEAD>.
-HealthMinutes  how long to wait for /health = 200 on the new image (default 8; the first pull
                of a new ~3 GB image alone can take about 3 minutes).
-ExpectPath     a path that only the new build serves (e.g. /api/v1/ai/campaign-match). The
                deploy counts as healthy only once /openapi.json lists it, so an old container
                still answering /health during the swap is not mistaken for the new one.
-SkipBuild      deploy a tag that is already in the registry (no docker build / push). Also the
                manual rollback: -SkipBuild -Tag <previous tag from scripts\.last_deploy.json>.
-LogWaitMinutes after a healthy deploy, wait this long, download the App Service logs and
                count 5xx responses, tracebacks and import errors since the switch (0 = skip).
-DryRun         read the current image, then print each stage and the commands it would run,
                without building, pushing, switching or writing anything.
-LogsOnly       read-only check of the running deployment: image, /health (+ -ExpectPath),
                flags and the log counts since -LogsSinceUtc (default: the last deploy's switch
                time in scripts\.last_deploy.json, else the last 30 minutes). Changes nothing.

Before any build or change the running image is printed ("Previous image") and written to
scripts\.last_deploy.json (gitignored), so a manual rollback always knows the target.

Local Docker is used because `az acr build` fails on this registry with "when specifying push,
at least one credential is required". Run from a clean checkout of the commit to deploy.

Secrets: nothing here prints app settings. `az webapp config container set` echoes the
registry password, so it runs with -o none and its output is never printed, even on failure.
Flags are shown as true/false only.
#>
param(
    [string]$Tag = "",
    [int]$HealthMinutes = 8,
    [string]$ExpectPath = "",
    [switch]$SkipBuild,
    [int]$LogWaitMinutes = 3,
    [switch]$DryRun,
    [switch]$LogsOnly,
    [string]$LogsSinceUtc = ""
)
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$StateFile = Join-Path $PSScriptRoot ".last_deploy.json"
$ResourceGroup = "rg-brandbridgeai-dev"
$WebApp = "brandbridgeai-api"
$Registry = "brandbridgeai"
$LoginServer = "brandbridgeai-cvd2hqeta6etgnbd.azurecr.io"
$Repository = "brandbridge-api"
$BaseUrl = "https://brandbridgeai-api-dsf5bwe0bag6a4cq.centralindia-01.azurewebsites.net"
$Flags = @("RAG_ENABLED", "RAG_LLM_ENABLED", "AI_CHAINS_ENABLED", "AI_WORKFLOW_ENABLED", "MATCHING_V2_ENABLED")

function Write-Stage { param([string]$Text) Write-Host "`n== $Text" -ForegroundColor Cyan }

# Runs a native command. Success is decided by $LASTEXITCODE only: stderr (docker and az write
# progress and warnings there) is not an error. Output streams to the console unless -Capture
# (stdout returned, not printed) or -Sensitive (never printed, not even on failure).
function Invoke-Native {
    param([string]$Stage, [string]$Exe, [string[]]$Arguments, [switch]$Capture, [switch]$Sensitive, [switch]$Changes)
    if ($DryRun -and $Changes) {
        Write-Host "  [dry run] $Exe $($Arguments -join ' ')"
        return
    }
    $all = New-Object System.Collections.Generic.List[string]
    $stdout = New-Object System.Collections.Generic.List[string]
    $saved = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Exe @Arguments 2>&1 | ForEach-Object {
            $line = "$_"
            $all.Add($line)
            if ($_ -isnot [System.Management.Automation.ErrorRecord]) { $stdout.Add($line) }
            if (-not $Capture -and -not $Sensitive) { Write-Host $line }
        }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $saved
    }
    if ($code -ne 0) {
        Write-Host "FAILED at stage '$Stage' (exit $code)" -ForegroundColor Red
        if ($Sensitive) {
            Write-Host "  (output withheld: this command's output can contain secrets)"
        } else {
            Write-Host "  last 20 lines:"
            $all | Select-Object -Last 20 | ForEach-Object { Write-Host "    $_" }
        }
        throw "stage '$Stage' failed (exit $code)"
    }
    if ($Capture) { return , $stdout.ToArray() }
}

function Get-RunningImage {
    $fx = Invoke-Native "read current image" az @("webapp", "show", "-g", $ResourceGroup, "-n", $WebApp,
        "--query", "siteConfig.linuxFxVersion", "-o", "tsv") -Capture
    return (($fx -join "") -replace '^DOCKER\|', '').Trim()
}

function Set-Image {
    param([string]$Image, [string]$Stage)
    # -o none and -Sensitive: this command's output includes DOCKER_REGISTRY_SERVER_PASSWORD.
    Invoke-Native "$Stage (container set)" az @("webapp", "config", "container", "set", "-g", $ResourceGroup,
        "-n", $WebApp, "--container-image-name", $Image, "-o", "none") -Sensitive -Changes
    Invoke-Native "$Stage (restart)" az @("webapp", "restart", "-g", $ResourceGroup, "-n", $WebApp, "-o", "none") -Changes
}

function Save-State {
    param([hashtable]$State)
    if ($DryRun) { Write-Host "  [dry run] would write $StateFile"; return }
    $State | ConvertTo-Json | Set-Content -Encoding utf8 $StateFile
}

function Wait-Healthy {
    param([int]$Minutes, [string]$Path)
    $start = Get-Date
    while (((Get-Date) - $start).TotalMinutes -lt $Minutes) {
        $elapsed = [math]::Round(((Get-Date) - $start).TotalSeconds)
        try {
            $health = Invoke-WebRequest -UseBasicParsing -TimeoutSec 20 "$BaseUrl/health"
            if ($health.StatusCode -eq 200) {
                if (-not $Path) { Write-Host "  ${elapsed}s: /health 200"; return $true }
                $schema = Invoke-WebRequest -UseBasicParsing -TimeoutSec 20 "$BaseUrl/openapi.json"
                if ($schema.Content.Contains("`"$Path")) { Write-Host "  ${elapsed}s: /health 200, $Path served"; return $true }
                Write-Host "  ${elapsed}s: /health 200 but $Path not served yet (old container?)"
            }
        } catch {
            $code = $_.Exception.Response.StatusCode.value__
            Write-Host "  ${elapsed}s: $(if ($code) { "HTTP $code" } else { 'no response' })"
        }
        Start-Sleep -Seconds 15
    }
    return $false
}

function Show-Flags {
    $names = ($Flags | ForEach-Object { "name=='$_'" }) -join " || "
    # -Sensitive: the captured JSON holds these settings' values; only true/false is printed.
    $json = Invoke-Native "read flags" az @("webapp", "config", "appsettings", "list", "-g", $ResourceGroup,
        "-n", $WebApp, "--query", "[?$names].{n:name,v:value}", "-o", "json") -Capture -Sensitive
    $rows = ($json -join "`n") | ConvertFrom-Json
    foreach ($flag in $Flags) {
        $row = $rows | Where-Object { $_.n -eq $flag }
        $value = if (-not $row) { "(not set: code default)" } elseif ($row.v -match '^(?i)(true|1|yes)$') { "true" } else { "false" }
        Write-Host ("  {0,-22} {1}" -f $flag, $value)
    }
}

# Downloads the App Service logs and counts problems in the container (*docker.log) lines since
# $SinceUtc. The zip is read in place with System.IO.Compression: Expand-Archive on Windows
# PowerShell fails on the Kudu trace file names in it, and nothing else in the zip is needed.
function Test-Logs {
    param([datetime]$SinceUtc)
    $dir = Join-Path ([IO.Path]::GetTempPath()) "bb_deploy_logs_$(Get-Date -Format yyyyMMddHHmmss)"
    New-Item -ItemType Directory $dir | Out-Null
    $zipPath = Join-Path $dir "logs.zip"
    try {
        try {
            Invoke-Native "download logs" az @("webapp", "log", "download", "-g", $ResourceGroup, "-n", $WebApp,
                "--log-file", $zipPath, "-o", "none") -Capture
        } catch {
            Write-Host "  log download failed; check the Log stream in the portal"; return
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $since = $SinceUtc.ToString("yyyy-MM-ddTHH:mm:ss")
        $all = New-Object System.Collections.Generic.List[string]
        $zip = [System.IO.Compression.ZipFile]::OpenRead($zipPath)
        try {
            foreach ($entry in $zip.Entries | Where-Object { $_.FullName -like "*docker.log" }) {
                $reader = New-Object System.IO.StreamReader($entry.Open())
                try {
                    while ($null -ne ($line = $reader.ReadLine())) {
                        if ($line -match '^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)' -and $Matches[1] -ge $since) { $all.Add($line) }
                    }
                } finally { $reader.Dispose() }
            }
        } finally { $zip.Dispose() }
        $lines = $all | Sort-Object -Unique
        $last = if ($lines) { ($lines | Select-Object -Last 1).Substring(0, 19) } else { "-" }
        Write-Host "  log lines since switch: $(@($lines).Count) (last at $last UTC)"
        Write-Host "  HTTP 5xx: $(@($lines | Select-String 'HTTP/1.1"\s+5\d\d').Count)"
        Write-Host "  tracebacks: $(@($lines | Select-String 'Traceback').Count)"
        Write-Host "  import errors: $(@($lines | Select-String 'ImportError|ModuleNotFoundError').Count)"
        Write-Host "  CRITICAL: $(@($lines | Select-String 'CRITICAL').Count)"
    } finally {
        Remove-Item -Recurse -Force $dir -ErrorAction SilentlyContinue
    }
}

Push-Location $Root
try {
    if ($LogsOnly) {
        # Read-only check of what is running now: image, /health (+ ExpectPath), flags, logs.
        Write-Stage "Check the running deployment (read-only)"
        Write-Host "Running: $((Get-RunningImage).Split('/')[-1])"
        if ($LogsSinceUtc) { $since = [datetime]::Parse($LogsSinceUtc).ToUniversalTime() }
        elseif (Test-Path $StateFile) { $since = [datetime]::Parse((Get-Content -Raw $StateFile | ConvertFrom-Json).started_utc).ToUniversalTime() }
        else { $since = (Get-Date).ToUniversalTime().AddMinutes(-30) }
        $healthy = Wait-Healthy -Minutes 1 -Path $ExpectPath
        if (-not $healthy) { Write-Host "  not healthy" -ForegroundColor Red }
        Write-Stage "Flags on App Service"
        Show-Flags
        Write-Stage "Logs since $($since.ToString('yyyy-MM-ddTHH:mm:ss')) UTC"
        Test-Logs -SinceUtc $since
        if (-not $healthy) { exit 1 }
        return
    }
    if ($DryRun) { Write-Host "DRY RUN: nothing is built, pushed, switched or written." -ForegroundColor Yellow }
    $commit = ((Invoke-Native "read commit" git @("rev-parse", "--short", "HEAD") -Capture) -join "").Trim()
    if (-not $Tag) { $Tag = "$(Get-Date -Format yyyy-MM-dd)-$commit" }
    if (Invoke-Native "check worktree" git @("status", "--porcelain", "--", "backend") -Capture) {
        Write-Warning "backend/ has uncommitted changes; they go into the image."
    }
    $Image = "${LoginServer}/${Repository}:$Tag"

    Write-Stage "Record the rollback target"
    $Previous = Get-RunningImage
    if (-not $Previous) { throw "could not read the web app's current image" }
    Write-Host "Previous image: $($Previous.Split('/')[-1])"
    Write-Host "New image:      $($Image.Split('/')[-1])"
    if ($Previous -eq $Image) {
        if (-not $DryRun) { throw "the web app already runs $Image" }
        Write-Host "  [dry run] the web app already runs this tag: a real run would stop here" -ForegroundColor Yellow
    }
    Save-State @{ previous_image = $Previous; previous_tag = $Previous.Split(':')[-1]; new_image = $Image
        commit = $commit; started_utc = (Get-Date).ToUniversalTime().ToString("o"); result = "started" }

    if ($SkipBuild) {
        Write-Stage "Build and push: skipped (-SkipBuild)"
    } else {
        Write-Stage "Registry login"
        Invoke-Native "acr login" az @("acr", "login", "-n", $Registry, "-o", "none") -Changes
        Write-Stage "Docker build"
        Invoke-Native "docker build" docker @("build", "--platform", "linux/amd64", "-t", $Image,
            "-f", "backend/Dockerfile", "backend") -Changes
        Write-Stage "Docker push"
        Invoke-Native "docker push" docker @("push", $Image) -Changes
    }

    Write-Stage "Check the tag is in the registry"
    $tags = Invoke-Native "list tags" az @("acr", "repository", "show-tags", "-n", $Registry,
        "--repository", $Repository, "-o", "tsv") -Capture
    if ($tags -contains $Tag) { Write-Host "  $Tag found" }
    elseif ($DryRun) { Write-Host "  [dry run] $Tag not in the registry yet (the build would push it)" }
    else { throw "tag $Tag is not in $Registry/$Repository" }

    Write-Stage "Switch $WebApp to $Tag"
    $switchedUtc = (Get-Date).ToUniversalTime()
    Set-Image $Image "switch"

    Write-Stage "Wait up to $HealthMinutes min for the new image$(if ($ExpectPath) { " (and $ExpectPath)" })"
    if ($DryRun) {
        Write-Host "  [dry run] poll $BaseUrl/health$(if ($ExpectPath) { " and /openapi.json for $ExpectPath" }) every 15 s"
        Write-Host "  [dry run] on failure: switch back to $($Previous.Split('/')[-1]), restart, check /health, exit 1"
        Write-Stage "Flags on App Service (current values)"
        Show-Flags
        Write-Host "  [dry run] then wait $LogWaitMinutes min and count 5xx / tracebacks / import errors in the logs"
        Write-Host "`nDry run done. Rollback target: $($Previous.Split('/')[-1])"
        return
    }
    if (-not (Wait-Healthy -Minutes $HealthMinutes -Path $ExpectPath)) {
        Write-Host "NOT HEALTHY after $HealthMinutes min: rolling back to $Previous" -ForegroundColor Red
        Set-Image $Previous "rollback"
        $ok = Wait-Healthy -Minutes $HealthMinutes -Path ""
        if ($ok) { Write-Host "Rollback healthy." } else { Write-Host "Rollback NOT healthy either: check the portal." -ForegroundColor Red }
        Write-Host "Running: $(Get-RunningImage)"
        Save-State @{ previous_image = $Previous; previous_tag = $Previous.Split(':')[-1]; new_image = $Image
            commit = $commit; started_utc = $switchedUtc.ToString("o"); result = "rolled_back" }
        exit 1
    }

    Write-Host "Running: $(Get-RunningImage)"
    Save-State @{ previous_image = $Previous; previous_tag = $Previous.Split(':')[-1]; new_image = $Image
        commit = $commit; started_utc = $switchedUtc.ToString("o"); result = "deployed" }
    Write-Stage "Flags on App Service"
    Show-Flags
    if ($LogWaitMinutes -gt 0) {
        Write-Stage "Wait $LogWaitMinutes min, then check the logs"
        Start-Sleep -Seconds ($LogWaitMinutes * 60)
        Test-Logs -SinceUtc $switchedUtc
    }
    Write-Host "`nDeployed $Tag. Roll back with: .\scripts\deploy_api.ps1 -SkipBuild -Tag $($Previous.Split(':')[-1])"
} finally {
    Pop-Location
}
