<#
Create or update a v1.1 SHADOW job: an Azure Container Apps scheduled Job (environment bb-env) that runs,
from the content WORKER image (brandbridge-worker),

    bash scripts/shadow_job.sh

which asks the database whether any post still needs scoring (nothing to do -> exits in seconds, nothing
downloaded), otherwise downloads the v1.1 release from Blob Storage (managed identity, every file checked
against SHA256SUMS) and runs one `content_shadow catch-up` pass. Shadow mode: it writes candidate
prediction rows only; nothing a user sees changes. Two schedules use this one script:

  .\infra\deployment\shadow_catchup_job.ps1 -ImageTag <worker tag> -Release content_bundles_v1_1_2026-12-02 `
        -ExcludedEmails "<comma separated>"                                  # new posts, every 10 minutes
  .\infra\deployment\shadow_catchup_job.ps1 -ImageTag <tag> -Release <release> -JobName bb-shadow-revisions `
        -Cron "0 23 * * *" -Pass revisions -TimeoutSeconds 5400 -ExcludedEmails "..."   # edited captions, nightly
  .\infra\deployment\shadow_catchup_job.ps1 -ImageTag <tag> -Release <release> -Update   # job exists: new image/settings
  .\infra\deployment\shadow_catchup_job.ps1 -RunNow -SkipCreate                          # start one run only
  .\infra\deployment\shadow_catchup_job.ps1 -Disable | -Enable                           # pause / resume the schedule
  add -DryRun to any of them: prints every command and the PATCH body, changes nothing.

-ImageTag     a brandbridge-worker tag that is already in ACR AND contains scripts/shadow_job.sh (build the
              worker image from a commit that has it; see docs/ml/content-understanding/SHADOW_RUNBOOK.md).
-Release      the folder name of the v1.1 release in the `models` container (scripts/ops/build_shadow_release.py
              builds it; upload it first, the job fails closed when it is missing or does not verify).
-ExcludedEmails / -ExcludedSplits   accounts and ml_split groups the shadow never scores (the same two
              settings the laptop run used). Not in this file: an email is personal data. Default split: test.
-Cpu/-Memory  default 2 / 4Gi: the models need about 1.1 GB just to load (measured), scoring adds batches.
-TimeoutSeconds  replica timeout, default 1500: a pass is resumable, so a long one just continues next time.
-Pass         new (default): posts with no v1.1 row yet. revisions: posts whose caption changed since they were
              scored; it reads every scored post, so give it its own nightly job, away from the 03:00 IST matching run
              (21:30 UTC, about 50 minutes) and away from the 10-minute job (the lock keeps them apart; the
              10-minute runs that meet it log "busy" and succeed).

The database URL is the Supabase SESSION pooler (port 5432), asked for here, masked, and stored as the job
secret "database-url"; never in this file, never printed, never in a log. The job's own managed identity gets
a pull role on the registry and "Storage Blob Data Reader" on the models storage account, no passwords.
The same two rules as the nightly job script: the start command and the secret go through a REST PATCH body
(a temporary owner-only file), never on an az command line.
#>
param(
    [string]$ImageTag = "",
    [string]$Release = "",
    [string]$JobName = "bb-shadow-job",
    [ValidateSet("new", "revisions")][string]$Pass = "new",
    [string]$ExcludedEmails = "",
    [string]$ExcludedSplits = "test",
    [string]$Cpu = "2",
    [string]$Memory = "4Gi",
    [int]$TimeoutSeconds = 1500,
    [string]$Cron = "*/10 * * * *",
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
$Registry = "brandbridgeai"
$LoginServer = "brandbridgeai-cvd2hqeta6etgnbd.azurecr.io"
$Repository = "brandbridge-worker"
$StorageAccount = "bbstoarage"
$ModelsContainer = "models"
$Placeholder = "mcr.microsoft.com/k8se/quickstart-jobs:latest"

function Write-Stage { param([string]$Text) Write-Host "`n== $Text" -ForegroundColor Cyan }

# Runs az. Success is decided by $LASTEXITCODE only. Output is never echoed unless -Show, because
# some az commands print secrets.
function Invoke-Az {
    param([string[]]$AzArgs, [switch]$Show)
    if ($DryRun) { Write-Host "  [dry run] az $($AzArgs -join ' ')" -ForegroundColor DarkGray; return "" }
    $all = & az @AzArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "az $($AzArgs[0..2] -join ' ') failed (exit $LASTEXITCODE)" }
    # stderr lines (the containerapp extension's "behavior of this command has been altered"
    # warning, for one) come back as ErrorRecords: they must not end up in a value that is read
    # back, such as a principal id.
    $out = @($all | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] })
    if ($Show) { $out | ForEach-Object { Write-Host $_ } }
    return ($out -join "`n")
}

# A brand-new managed identity is not always known to Entra yet: the first role assignment can fail
# for a short while ("PrincipalNotFound"). Retry, and show Azure's message (a role assignment's
# output holds no secret).
function New-RoleAssignment {
    param([string]$Principal, [string]$Role, [string]$Scope)
    $roleArgs = @("role", "assignment", "create", "--assignee-object-id", $Principal,
                  "--assignee-principal-type", "ServicePrincipal", "--role", $Role,
                  "--scope", $Scope, "-o", "none")
    if ($DryRun) { Write-Host "  [dry run] az $($roleArgs -join ' ')" -ForegroundColor DarkGray; return }
    for ($try = 1; $try -le 8; $try++) {
        $out = & az @roleArgs 2>&1
        if ($LASTEXITCODE -eq 0) { return }
        $message = ($out | Where-Object { $_ -notmatch "behavior of this command" }) -join " "
        if ($try -eq 8) { throw "az role assignment create ($Role) failed after $try tries: $message" }
        Write-Host "  not ready yet ($try/8), retrying in 20 s: $message" -ForegroundColor Yellow
        Start-Sleep -Seconds 20
    }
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
        command = @("bash")
        args = @("scripts/shadow_job.sh")
        resources = @{ cpu = [double]$Cpu; memory = $Memory }
        env = @(
            @{ name = "DATABASE_URL"; secretRef = "database-url" },
            @{ name = "SHADOW_RELEASE"; value = $Release },
            @{ name = "SHADOW_PASS"; value = $Pass },
            @{ name = "CONTENT_SHADOW_EXCLUDED_EMAILS"; value = $ExcludedEmails },
            @{ name = "CONTENT_SHADOW_EXCLUDED_SPLITS"; value = $ExcludedSplits },
            @{ name = "BRANDBRIDGE_MODELS_ACCOUNT"; value = $StorageAccount },
            @{ name = "BRANDBRIDGE_MODELS_CONTAINER"; value = $ModelsContainer },
            @{ name = "TOKENIZERS_PARALLELISM"; value = "false" },
            @{ name = "PYTHONUNBUFFERED"; value = "1" })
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
    if (-not $ImageTag) { throw "-ImageTag is required (a brandbridge-worker tag from ACR)." }
    if (-not $Release) { throw "-Release is required (the v1.1 release folder name in the models container)." }
    if ($Release -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$') { throw "-Release is not a valid release name." }
    $Image = "$LoginServer/${Repository}:$ImageTag"
    Write-Stage "Checking that $Repository`:$ImageTag is in $Registry"
    $tags = Invoke-Az @("acr", "repository", "show-tags", "-n", $Registry, "--repository", $Repository, "-o", "tsv")
    if (-not $DryRun -and (($tags -split "`n") -notcontains $ImageTag)) {
        throw "Tag $ImageTag is not in the registry. Build and push the worker image first (see the runbook)."
    }

    # The placeholder container needs no settings: the real ones (and the secret) go through the PATCH.
    $plainEnv = @("PYTHONUNBUFFERED=1")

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

        $exists = $false
        if (-not $DryRun) {
            & az containerapp job show -n $JobName -g $ResourceGroup --query name -o tsv 2>&1 | Out-Null
            $exists = ($LASTEXITCODE -eq 0)
        }
        if ($exists) {
            Write-Stage "$JobName exists already (an earlier run stopped half way): continuing with the roles and the settings"
        } else {
        Write-Stage "Creating $JobName (placeholder image first; the registry role and the secret come next)"
        Invoke-Az (@("containerapp", "job", "create", "-n", $JobName, "-g", $ResourceGroup,
                     "--environment", $Environment, "--trigger-type", "Schedule",
                     "--cron-expression", $Cron, "--parallelism", "1", "--replica-completion-count", "1",
                     "--replica-timeout", "$TimeoutSeconds", "--replica-retry-limit", "0",
                     "--image", $Placeholder, "--cpu", $Cpu, "--memory", $Memory,
                     "--mi-system-assigned",
                     "--env-vars") + $plainEnv + @("-o", "none"))
        }

        $mode = (Invoke-Az @("acr", "show", "-n", $Registry, "--query", "roleAssignmentMode", "-o", "tsv")).Trim()
        $PullRole = if ($mode -eq "AbacRepositoryPermissions" -or $DryRun) { "Container Registry Repository Reader" } else { "AcrPull" }
        Write-Stage "Letting the job's identity pull from $Registry ($PullRole)"
        $principal = (Invoke-Az @("containerapp", "job", "show", "-n", $JobName, "-g", $ResourceGroup,
                                  "--query", "identity.principalId", "-o", "tsv")).Trim()
        $acrId = (Invoke-Az @("acr", "show", "-n", $Registry, "--query", "id", "-o", "tsv")).Trim()
        New-RoleAssignment -Principal $principal -Role $PullRole -Scope $acrId
        Write-Stage "Letting the job's identity read the v1.1 release ($StorageAccount, Storage Blob Data Reader)"
        $storageId = (Invoke-Az @("storage", "account", "show", "-n", $StorageAccount, "-g", $ResourceGroup,
                                  "--query", "id", "-o", "tsv")).Trim()
        New-RoleAssignment -Principal $principal -Role "Storage Blob Data Reader" -Scope $storageId
        if (-not $DryRun) { Write-Host "  waiting 90 s for the roles to apply"; Start-Sleep -Seconds 90 }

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
    Write-Host "Job $JobName, schedule '$Cron' UTC, image $ImageTag, release $Release, pass '$Pass'" -ForegroundColor Green
}

if ($RunNow) {
    Write-Stage "Starting one execution now"
    $name = Invoke-Az @("containerapp", "job", "start", "-n", $JobName, "-g", $ResourceGroup,
                        "--query", "name", "-o", "tsv")
    Write-Host "Execution: $($name.Trim())"
    Write-Host "Check: az containerapp job execution list -n $JobName -g $ResourceGroup -o table"
    Write-Host "A run with nothing to score ends in seconds; one with work takes a few minutes (timeout $TimeoutSeconds s)."
    Write-Host "Logs: az containerapp job logs show -n $JobName -g $ResourceGroup --container $JobName --execution <name>"
}
