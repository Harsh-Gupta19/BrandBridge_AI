<#
Choose which content models answer creators' analysis requests on the LIVE worker job (bb-content-job):
the current set (v1) or content models v1.1. One setting on the same job: same schedule, same queue,
same secrets. DRY RUN BY DEFAULT: it prints what it would change and changes nothing until -Apply
(and the typed phrase).

  .\infra\deployment\content_job_model_set.ps1 -Set v1.1 -ImageTag 2026-12-02-61df697 `
        -Release content_bundles_v1_1_2026-12-02                   # dry run: the plan and the checks
  ... same line + -Apply                                           # change it (typed phrase)
  ... same line + -Apply -RunNow                                   # and start one execution now
  .\infra\deployment\content_job_model_set.ps1 -Set v1 -Apply      # the way back (setting removed, 1 CPU / 2 Gi)

What -Apply changes, and nothing else (the job is read first and every other field is sent back as it was):
  v1.1   image = -ImageTag (required: only the new worker image knows CONTENT_MODEL_SET)
         env  + CONTENT_MODEL_SET=v1.1, SHADOW_RELEASE=<-Release>
         size   2 CPU / 4 Gi by default (the v1.1 models need about 1.1 GB; -Cpu / -Memory override)
  v1     env  - CONTENT_MODEL_SET, SHADOW_RELEASE; size back to 1 CPU / 2 Gi; the image stays unless
         -ImageTag is given (the new image runs the current models by default, so it can stay)
It never touches the secrets, the registry login, the schedule or the timeout. WATCH_ARGS decides WHO is answered
and is left alone unless you pass -WatchArgs: with "--split test" only the test group (a trial can not reach real
creators); without --split every creator whose request is waiting.

  ... -WatchArgs "--max-creators 50"                  # answer EVERY creator (drops --split test)
  ... -WatchArgs "--split test --max-creators 50"     # back to test creators only

Answering real creators with v1.1 before the registry's active set is switched shows them a v1.1 summary that
matching does not use yet (usable_for_matching is false until the switch); switch the registry first, or do both
in one maintenance window (docs/ml/content-understanding/SHADOW_RUNBOOK.md, 6a and 6b).

Checks before -Apply (all read only): the image tag is in ACR; for v1.1 the release is in the models container
(its SHA256SUMS) and the job's identity can read the storage account; WATCH_ARGS is shown, with a warning when
it has no --split. Same rules as the other infra scripts: nothing secret on an az command line (the PATCH body
holds only secret REFERENCES and goes through a temporary owner-only file), az output is never echoed.
#>
param(
    [Parameter(Mandatory = $true)][ValidateSet("v1", "v1.1")][string]$Set,
    [string]$ImageTag = "",
    [string]$Release = "",
    [string]$JobName = "bb-content-job",
    [string]$Cpu = "",
    [string]$Memory = "",
    [string]$WatchArgs,
    [switch]$Apply,
    [switch]$RunNow
)
$ErrorActionPreference = "Stop"

$ResourceGroup = "rg-brandbridgeai-dev"
$Registry = "brandbridgeai"
$LoginServer = "brandbridgeai-cvd2hqeta6etgnbd.azurecr.io"
$Repository = "brandbridge-worker"
$StorageAccount = "bbstoarage"
$ModelsContainer = "models"
$ApiVersion = "2024-03-01"
$Phrase = "CHANGE $JobName"
$Managed = @("CONTENT_MODEL_SET", "SHADOW_RELEASE")

function Write-Stage { param([string]$Text) Write-Host "`n== $Text" -ForegroundColor Cyan }

# Runs az; success is decided by $LASTEXITCODE only. stderr lines (the containerapp extension's warning, for
# one) are dropped from the value that is read back.
function Invoke-Az {
    param([string[]]$AzArgs)
    $all = & az @AzArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "az $($AzArgs[0..2] -join ' ') failed (exit $LASTEXITCODE)" }
    return (@($all | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] }) -join "`n")
}

function New-SecretFile {
    $path = [System.IO.Path]::GetTempFileName()
    if ($IsWindows -or $env:OS -eq "Windows_NT") {
        & icacls $path /inheritance:r /grant:r "$($env:USERNAME):(R,W)" *> $null
    } else {
        & chmod 600 $path
    }
    return $path
}
function Remove-SecretFile {
    param([string]$Path)
    if ($Path -and (Test-Path -LiteralPath $Path)) {
        try { [System.IO.File]::WriteAllText($Path, (" " * 4096)) } catch { }
        Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    }
}

if ($Set -eq "v1.1") {
    if (-not $ImageTag) { throw "-ImageTag is required for v1.1 (a brandbridge-worker tag that has the v1.1 worker)." }
    if (-not $Release) { throw "-Release is required for v1.1 (the release folder in the models container)." }
    if ($Release -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$') { throw "-Release is not a valid release name." }
}

# ---- read the job as it is --------------------------------------------------------------------------------
Write-Stage "Reading $JobName"
$job = (Invoke-Az @("containerapp", "job", "show", "-n", $JobName, "-g", $ResourceGroup, "-o", "json")) | ConvertFrom-Json
$container = $job.properties.template.containers[0]
$currentImage = $container.image
$currentSet = (@($container.env | Where-Object { $_.name -eq "CONTENT_MODEL_SET" }).value | Select-Object -First 1)
if (-not $currentSet) { $currentSet = "v1 (not set)" }
$watch = (@($container.env | Where-Object { $_.name -eq "WATCH_ARGS" }).value | Select-Object -First 1)
Write-Host "  image   $($currentImage -replace '^.*/', '')"
Write-Host "  size    $($container.resources.cpu) CPU / $($container.resources.memory)"
Write-Host "  models  $currentSet"
Write-Host "  WATCH_ARGS  '$watch'"
if ($watch -notmatch '--split') {
    Write-Host "  WARNING: WATCH_ARGS has no --split: this job answers EVERY creator's requests." -ForegroundColor Yellow
}

# ---- the new container: the live one with only these fields changed -------------------------------------------
$newImage = if ($ImageTag) { "$LoginServer/${Repository}:$ImageTag" } else { $currentImage }
$newCpu = if ($Cpu) { [double]$Cpu } elseif ($Set -eq "v1.1") { 2.0 } else { 1.0 }
$newMemory = if ($Memory) { $Memory } elseif ($Set -eq "v1.1") { "4Gi" } else { "2Gi" }
$env = @()
foreach ($e in $container.env) {
    if ($Managed -contains $e.name) { continue }
    if ($e.secretRef) { $env += @{ name = $e.name; secretRef = $e.secretRef } }   # a reference, never a value
    elseif ($e.name -eq "WATCH_ARGS" -and $PSBoundParameters.ContainsKey("WatchArgs")) { $env += @{ name = "WATCH_ARGS"; value = $WatchArgs } }
    else { $env += @{ name = $e.name; value = [string]$e.value } }
}
if ($Set -eq "v1.1") {
    $env += @{ name = "CONTENT_MODEL_SET"; value = "v1.1" }
    $env += @{ name = "SHADOW_RELEASE"; value = $Release }
}
# Built from an explicit list of fields (the live job supplies the values), so the request holds only what
# the API accepts: no read-only fields, and an env var has a value OR a secret reference, never both.
$newContainer = [ordered]@{
    name      = $container.name
    image     = $newImage
    resources = @{ cpu = $newCpu; memory = $newMemory }
    env       = $env
}
foreach ($field in @("command", "args", "probes", "volumeMounts")) {
    if ($container.$field -and @($container.$field).Count -gt 0) { $newContainer[$field] = @($container.$field) }
}

Write-Stage "The change ($JobName -> $Set)"
Write-Host "  image   $($currentImage -replace '^.*/', '')  ->  $($newImage -replace '^.*/', '')"
Write-Host "  size    $($container.resources.cpu) CPU / $($container.resources.memory)  ->  $newCpu CPU / $newMemory"
Write-Host "  models  $currentSet  ->  $Set"
if ($Set -eq "v1.1") { Write-Host "  release $Release (SHADOW_RELEASE)" }
if ($PSBoundParameters.ContainsKey("WatchArgs")) {
    Write-Host "  WATCH_ARGS  '$watch'  ->  '$WatchArgs'"
    if ($WatchArgs -notmatch '--split') {
        Write-Host "  WARNING: no --split: this job will answer EVERY creator's requests (real creators included)." -ForegroundColor Yellow
    }
    Write-Host "  unchanged: secrets, registry login, schedule, timeout, every other setting"
} else {
    Write-Host "  unchanged: secrets, registry login, schedule, timeout, WATCH_ARGS, every other setting"
}

# ---- checks (read only) -----------------------------------------------------------------------------------
Write-Stage "Checks"
$ok = $true
if ($ImageTag) {
    $tags = (Invoke-Az @("acr", "repository", "show-tags", "-n", $Registry, "--repository", $Repository, "-o", "tsv")) -split "`n"
    $has = $tags -contains $ImageTag
    Write-Host "  [$(if ($has) { 'ok' } else { 'NO' })] image tag $ImageTag is in $Registry"
    $ok = $ok -and $has
}
if ($Set -eq "v1.1") {
    $blobs = (Invoke-Az @("storage", "blob", "list", "--account-name", $StorageAccount, "-c", $ModelsContainer,
                          "--prefix", "$Release/SHA256SUMS", "--auth-mode", "login", "--query", "length(@)", "-o", "tsv")).Trim()
    $has = ($blobs -eq "1")
    Write-Host "  [$(if ($has) { 'ok' } else { 'NO' })] release $Release (with SHA256SUMS) is in the models container"
    $ok = $ok -and $has
    $principal = $job.identity.principalId
    $storageId = (Invoke-Az @("storage", "account", "show", "-n", $StorageAccount, "-g", $ResourceGroup, "--query", "id", "-o", "tsv")).Trim()
    $roles = (Invoke-Az @("role", "assignment", "list", "--assignee", $principal, "--scope", $storageId,
                          "--query", "[].roleDefinitionName", "-o", "tsv"))
    $can = ($roles -match "Storage Blob Data (Reader|Contributor|Owner)")
    Write-Host "  [$(if ($can) { 'ok' } else { 'NO' })] the job's identity can read $StorageAccount"
    $ok = $ok -and [bool]$can
}
if (-not $ok) { throw "A check failed: nothing changed. Fix it and run again." }

$body = @{ properties = @{ template = @{ containers = @($newContainer) } } } | ConvertTo-Json -Depth 20
if (-not $Apply) {
    Write-Host "`nThe request body (secret REFERENCES only, never values):" -ForegroundColor DarkGray
    Write-Host $body -ForegroundColor DarkGray
    Write-Host "`nDry run: nothing was changed. Add -Apply to make this change." -ForegroundColor Green
    return
}

# ---- apply (typed phrase) ---------------------------------------------------------------------------------
Write-Stage "Applying"
$typed = Read-Host "Type '$Phrase' to change the LIVE worker job"
if ($typed.Trim() -ne $Phrase) { throw "Confirmation did not match: nothing changed." }
$subscription = (Invoke-Az @("account", "show", "--query", "id", "-o", "tsv")).Trim()
$url = "https://management.azure.com/subscriptions/$subscription/resourceGroups/$ResourceGroup" +
       "/providers/Microsoft.App/jobs/${JobName}?api-version=$ApiVersion"
$file = New-SecretFile
try {
    [System.IO.File]::WriteAllText($file, $body)
    $out = & az rest --method patch --url $url --headers "Content-Type=application/json" --body "@$file" -o none 2>&1
    if ($LASTEXITCODE -ne 0) { throw "az rest patch failed (exit $LASTEXITCODE): $(($out | Out-String).Trim())" }
} finally {
    Remove-SecretFile $file
}
Write-Host "$JobName now answers requests with: $Set" -ForegroundColor Green

if ($RunNow) {
    Write-Stage "Starting one execution now"
    $name = (Invoke-Az @("containerapp", "job", "start", "-n", $JobName, "-g", $ResourceGroup, "--query", "name", "-o", "tsv")).Trim()
    Write-Host "Execution: $name"
    Write-Host "Check: az containerapp job execution list -n $JobName -g $ResourceGroup -o table"
}
