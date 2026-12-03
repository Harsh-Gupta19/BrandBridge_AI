<#
Create or update the nightly matching job: an Azure Container Apps scheduled Job (bb-matching-nightly,
environment bb-env) that runs, from the API image,

    python -m scripts.discovery generate-all --apply --yes-scheduled

every night at 21:30 UTC (03:00 IST). It refreshes every live campaign's stored matches and each
creator's top campaigns, and removes creator tops on campaigns that are no longer live (A1).

  .\infra\deployment\nightly_matching_job.ps1 -ImageTag 2026-12-01-abcdef1 [-RunNow]
  .\infra\deployment\nightly_matching_job.ps1 -ImageTag <tag> -Update      # job exists: new image
  .\infra\deployment\nightly_matching_job.ps1 -RunNow -SkipCreate           # start one run only
  .\infra\deployment\nightly_matching_job.ps1 -Disable | -Enable            # pause / resume schedule
  .\infra\deployment\nightly_matching_job.ps1 -ImageTag <tag> -DryRun       # print, change nothing

-ImageTag     a brandbridge-api tag that is already in ACR AND contains scripts/discovery.py
              (the Dockerfile copies it since the A2 change): deploy the API first.
-Cpu/-Memory  default 1 / 2Gi: a local dry run over 216 live campaigns took 12.4 min, one core,
              peak 620 MB; the real run (writes, remote database) took ~31 min on 29 Nov.
-TimeoutSeconds  replica timeout, default 7200 (room for a slow night; a run is ~30-50 min).
-ReviewPerCampaign  how many creators who need a human check (REVIEW) the run stores per campaign
              (MATCHING_STORE_REVIEW_PER_CAMPAIGN), default 50, 0 = eligible only. Give the API's
              App Service setting the same value, or a regenerate and the night run disagree.
-RunNow       after creating or updating, start one execution and print its name.
-Update       the job exists already: change its image (and settings) instead of creating it.

The database URL is the Supabase SESSION pooler (port 5432). It is asked for here, masked, and
stored as the job secret "database-url"; it is never in this file, never printed, never in a
log. Registry pull uses the job's own managed identity (a pull role on the registry), no registry password. The role depends on the
registry's permission mode: brandbridgeai uses ABAC repository permissions, where AcrPull grants
nothing and "Container Registry Repository Reader" is the pull role; a classic registry uses AcrPull.

Two things never go on an az command line (30 Nov 2026, found when the job was first created):
  * the job's start command and arguments: `az containerapp job update --command/--args` is rejected
    by az ("unrecognized arguments"), so they are sent in the body of a REST PATCH (az rest);
  * the database URL: on Windows `az` is az.cmd, so every argument passes through cmd.exe, where
    & % ^ | ! in a password break or change it. The URL goes only into the PATCH body, which is a
    temporary file (owner-only access, overwritten and deleted when the script ends); az sees just
    the file's path.
#>
param(
    [string]$ImageTag = "",
    [string]$Cpu = "1",
    [string]$Memory = "2Gi",
    [int]$TimeoutSeconds = 7200,
    [int]$ReviewPerCampaign = 50,
    [string]$Cron = "30 21 * * *",
    [switch]$RunNow,
    [switch]$Update,
    [switch]$SkipCreate,
    [switch]$Disable,
    [switch]$Enable,
    [switch]$DryRun
)
$ErrorActionPreference = "Stop"

$ResourceGroup = "rg-brandbridgeai-dev"
$Environment = "bb-env"
$JobName = "bb-matching-nightly"
$Registry = "brandbridgeai"
$LoginServer = "brandbridgeai-cvd2hqeta6etgnbd.azurecr.io"
$Repository = "brandbridge-api"
$Placeholder = "mcr.microsoft.com/k8se/quickstart-jobs:latest"

function Write-Stage { param([string]$Text) Write-Host "`n== $Text" -ForegroundColor Cyan }

# Runs az. Success is decided by $LASTEXITCODE only. Output is never echoed unless -Show, because
# some az commands print secrets.
function Invoke-Az {
    param([string[]]$AzArgs, [switch]$Show)
    if ($DryRun) { Write-Host "  [dry run] az $($AzArgs -join ' ')" -ForegroundColor DarkGray; return "" }
    $all = & az @AzArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "az $($AzArgs[0..2] -join ' ') failed (exit $LASTEXITCODE)" }
    # stderr lines (the containerapp extension's "behavior of this command has been altered" warning,
    # for one) come back as ErrorRecords: they must not end up in a value that is read back, such as a
    # container name or a principal id (that made the container name an invalid DNS label).
    $out = @($all | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] })
    if ($Show) { $out | ForEach-Object { Write-Host $_ } }
    return ($out -join "`n")
}

$ApiVersion = "2024-03-01"

# A temporary file for a request body that may hold a secret: created empty, restricted to the
# current user, then written; overwritten and deleted by Remove-SecretFile.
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

# PATCH the job through the ARM REST API. $Body is a hashtable; it is written to a temporary file
# and az gets only "@<path>". The job's secret value is never printed (in -DryRun it is the literal
# <masked>) and the file is gone when this returns. az rest's own error text (the
# service's answer, never the request) is shown on failure, which az's exit code alone does not say.
function Invoke-JobPatch {
    param([hashtable]$Body, [string]$What)
    $json = ConvertTo-Json -InputObject $Body -Depth 12
    if ($DryRun) {
        Write-Host "  [dry run] az rest --method patch  (job $JobName, $What); body:" -ForegroundColor DarkGray
        Write-Host $json -ForegroundColor DarkGray   # the secret is the literal <masked> in a dry run
        return
    }
    $subscription = (Invoke-Az @("account", "show", "--query", "id", "-o", "tsv")).Trim()
    $url = "https://management.azure.com/subscriptions/$subscription/resourceGroups/$ResourceGroup" +
           "/providers/Microsoft.App/jobs/${JobName}?api-version=$ApiVersion"
    $file = New-SecretFile
    try {
        [System.IO.File]::WriteAllText($file, $json)
        $out = & az rest --method patch --url $url --headers "Content-Type=application/json" `
                         --body "@$file" -o none 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw "az rest patch ($What) failed (exit $LASTEXITCODE): $(($out | Out-String).Trim())"
        }
    } finally {
        Remove-SecretFile $file
    }
}

# The container section of the job template: the image, the start command and the settings.
function New-JobContainer {
    param([string]$ContainerName, [string]$Image)
    return @{
        name = $ContainerName
        image = $Image
        command = @("python")
        args = @("-m", "scripts.discovery", "generate-all", "--apply", "--yes-scheduled")
        resources = @{ cpu = [double]$Cpu; memory = $Memory }
        env = @(
            @{ name = "DATABASE_URL"; secretRef = "database-url" },
            @{ name = "MATCHING_SCHEDULED_RUN"; value = "true" },
            @{ name = "MATCHING_V2_ENABLED"; value = "true" },
            @{ name = "PYTHONUNBUFFERED"; value = "1" },
            @{ name = "MATCHING_STORE_REVIEW_PER_CAMPAIGN"; value = "$ReviewPerCampaign" })
    }
}

function Get-ContainerName {
    if ($DryRun) { return $JobName }
    $name = (Invoke-Az @("containerapp", "job", "show", "-n", $JobName, "-g", $ResourceGroup,
                         "--query", "properties.template.containers[0].name", "-o", "tsv")).Trim()
    if ($name) { return $name } else { return $JobName }
}

if ($Disable -or $Enable) {
    # A scheduled job has no pause switch; set a cron that never fires (30 Feb) to disable.
    $expr = if ($Disable) { "0 0 30 2 *" } else { $Cron }
    Write-Stage "$(if ($Disable) { 'Disabling' } else { 'Enabling' }) the schedule ($expr)"
    Invoke-Az @("containerapp", "job", "update", "-n", $JobName, "-g", $ResourceGroup,
                "--cron-expression", $expr, "-o", "none")
    return
}

if (-not $SkipCreate) {
    if (-not $ImageTag) { throw "-ImageTag is required (a brandbridge-api tag from ACR)." }
    $Image = "$LoginServer/${Repository}:$ImageTag"
    Write-Stage "Checking that $Repository`:$ImageTag is in $Registry"
    $tags = Invoke-Az @("acr", "repository", "show-tags", "-n", $Registry, "--repository", $Repository, "-o", "tsv")
    if (-not $DryRun -and (($tags -split "`n") -notcontains $ImageTag)) {
        throw "Tag $ImageTag is not in the registry. Deploy the API first (scripts\deploy_api.ps1)."
    }

    # Settings that hold no secret can safely go on the az command line; the command, the arguments
    # and the secret-backed variable go through the PATCH (see the header).
    $plainEnv = @("MATCHING_SCHEDULED_RUN=true", "MATCHING_V2_ENABLED=true", "PYTHONUNBUFFERED=1",
                  "MATCHING_STORE_REVIEW_PER_CAMPAIGN=$ReviewPerCampaign")

    if ($Update) {
        Write-Stage "Updating $JobName to $ImageTag"
        $container = New-JobContainer -ContainerName (Get-ContainerName) -Image $Image
        Invoke-JobPatch -What "image $ImageTag, command, settings" -Body @{
            properties = @{ template = @{ containers = @($container) } } }
    } else {
        Write-Stage "Database secret"
        if ($DryRun) {
            $plain = "<masked>"
        } else {
            $secure = Read-Host "Supabase SESSION pooler URL (port 5432, postgresql+psycopg://...) - masked" -AsSecureString
            $plain = [System.Net.NetworkCredential]::new("", $secure).Password
            if (-not $plain.StartsWith("postgresql+psycopg://")) { throw "The URL must start with postgresql+psycopg://" }
        }

        Write-Stage "Creating $JobName (placeholder image first; the registry role and the secret come next)"
        Invoke-Az (@("containerapp", "job", "create", "-n", $JobName, "-g", $ResourceGroup,
                     "--environment", $Environment, "--trigger-type", "Schedule",
                     "--cron-expression", $Cron, "--parallelism", "1", "--replica-completion-count", "1",
                     "--replica-timeout", "$TimeoutSeconds", "--replica-retry-limit", "1",
                     "--image", $Placeholder, "--cpu", $Cpu, "--memory", $Memory,
                     "--mi-system-assigned",
                     "--env-vars") + $plainEnv + @("-o", "none"))

        $mode = (Invoke-Az @("acr", "show", "-n", $Registry, "--query", "roleAssignmentMode", "-o", "tsv")).Trim()
        $PullRole = if ($mode -eq "AbacRepositoryPermissions" -or $DryRun) { "Container Registry Repository Reader" } else { "AcrPull" }
        Write-Stage "Letting the job's identity pull from $Registry ($PullRole)"
        $principal = (Invoke-Az @("containerapp", "job", "show", "-n", $JobName, "-g", $ResourceGroup,
                                  "--query", "identity.principalId", "-o", "tsv")).Trim()
        $acrId = (Invoke-Az @("acr", "show", "-n", $Registry, "--query", "id", "-o", "tsv")).Trim()
        Invoke-Az @("role", "assignment", "create", "--assignee-object-id", $principal,
                    "--assignee-principal-type", "ServicePrincipal", "--role", $PullRole,
                    "--scope", $acrId, "-o", "none")
        if (-not $DryRun) { Write-Host "  waiting 90 s for the role to apply"; Start-Sleep -Seconds 90 }

        Write-Stage "Switching the job to $Image, with the database secret and the start command"
        Invoke-Az @("containerapp", "job", "registry", "set", "-n", $JobName, "-g", $ResourceGroup,
                    "--server", $LoginServer, "--identity", "system", "-o", "none")
        $container = New-JobContainer -ContainerName (Get-ContainerName) -Image $Image
        try {
            Invoke-JobPatch -What "image $ImageTag, secret, command, settings" -Body @{
                properties = @{
                    configuration = @{ secrets = @(@{ name = "database-url"; value = $plain }) }
                    template = @{ containers = @($container) } } }
        } finally {
            $plain = $null
        }
    }
    Write-Host "Schedule: '$Cron' UTC (03:00 IST), image $ImageTag" -ForegroundColor Green
}

if ($RunNow) {
    Write-Stage "Starting one execution now"
    $name = Invoke-Az @("containerapp", "job", "start", "-n", $JobName, "-g", $ResourceGroup,
                        "--query", "name", "-o", "tsv")
    Write-Host "Execution: $($name.Trim())"
    Write-Host "Check: az containerapp job execution list -n $JobName -g $ResourceGroup -o table"
    Write-Host "A run takes about 30-50 minutes (timeout 2 h); the last log line is the JSON summary."
}
