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
-RunNow       after creating or updating, start one execution and print its name.
-Update       the job exists already: change its image (and settings) instead of creating it.

The database URL is the Supabase SESSION pooler (port 5432). It is asked for here, masked, and
stored as the job secret "database-url"; it is never in this file, never printed, never in a
log. Registry pull uses the job's own managed identity (a pull role on the registry), no registry password. The role depends on the
registry's permission mode: brandbridgeai uses ABAC repository permissions, where AcrPull grants
nothing and "Container Registry Repository Reader" is the pull role; a classic registry uses AcrPull.
#>
param(
    [string]$ImageTag = "",
    [string]$Cpu = "1",
    [string]$Memory = "2Gi",
    [int]$TimeoutSeconds = 7200,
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
    $out = & az @AzArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "az $($AzArgs[0..2] -join ' ') failed (exit $LASTEXITCODE)" }
    if ($Show) { $out | ForEach-Object { Write-Host $_ } }
    return ($out -join "`n")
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

    $commandArgs = @("--command", "python", "--args", "-m,scripts.discovery,generate-all,--apply,--yes-scheduled")
    $envVars = @("DATABASE_URL=secretref:database-url", "MATCHING_SCHEDULED_RUN=true",
                 "MATCHING_V2_ENABLED=true", "PYTHONUNBUFFERED=1")

    if ($Update) {
        Write-Stage "Updating $JobName to $ImageTag"
        Invoke-Az (@("containerapp", "job", "update", "-n", $JobName, "-g", $ResourceGroup,
                     "--image", $Image, "--cpu", $Cpu, "--memory", $Memory,
                     "--set-env-vars") + $envVars + $commandArgs + @("-o", "none"))
    } else {
        Write-Stage "Database secret"
        if ($DryRun) {
            $plain = "<masked>"
        } else {
            $secure = Read-Host "Supabase SESSION pooler URL (port 5432, postgresql+psycopg://...) - masked" -AsSecureString
            $plain = [System.Net.NetworkCredential]::new("", $secure).Password
            if (-not $plain.StartsWith("postgresql+psycopg://")) { throw "The URL must start with postgresql+psycopg://" }
        }

        Write-Stage "Creating $JobName (placeholder image first; the registry role comes next)"
        Invoke-Az (@("containerapp", "job", "create", "-n", $JobName, "-g", $ResourceGroup,
                     "--environment", $Environment, "--trigger-type", "Schedule",
                     "--cron-expression", $Cron, "--parallelism", "1", "--replica-completion-count", "1",
                     "--replica-timeout", "$TimeoutSeconds", "--replica-retry-limit", "1",
                     "--image", $Placeholder, "--cpu", $Cpu, "--memory", $Memory,
                     "--mi-system-assigned", "--secrets", "database-url=$plain",
                     "--env-vars") + $envVars + @("-o", "none"))
        $plain = $null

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

        Write-Stage "Switching the job to $Image"
        Invoke-Az @("containerapp", "job", "registry", "set", "-n", $JobName, "-g", $ResourceGroup,
                    "--server", $LoginServer, "--identity", "system", "-o", "none")
        Invoke-Az (@("containerapp", "job", "update", "-n", $JobName, "-g", $ResourceGroup,
                     "--image", $Image) + $commandArgs + @("-o", "none"))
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
