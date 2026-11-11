<#
Restore the frozen dump (brandbridge_freeze_v1.dump) into the local, writable work database
brandbridge-work (infra/docker/docker-compose.work.yml, 127.0.0.1:5435). Model development only:
this never touches Supabase or the read-only freeze container.

  .\scripts\restore_work_db.ps1 [-Dump PATH] [-Reset]

WORK_POSTGRES_PASSWORD is read from the root .env by docker compose; it is never printed.
-Reset drops and recreates the "brandbridge" database inside brandbridge-work first.
Same steps as scripts/restore_work_db.sh.
#>
param(
    [string]$Dump = "",
    [switch]$Reset
)
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$EnvFile = Join-Path $Root ".env"
$ComposeFile = Join-Path $Root "infra/docker/docker-compose.work.yml"
$Container = "brandbridge-work"
$FreezeContainer = "freeze"
$DumpName = "brandbridge_freeze_v1.dump"
$DumpSha256 = "5184e6491494de587a75aea4a5b4c3eb1dc889ba44b26d7ad7206e1e8d5c3af9"
$BbData = if ($env:BB_DATA) { $env:BB_DATA } else { Join-Path $HOME "brandbridge_data" }

function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe $($Arguments -join ' ') failed (exit $LASTEXITCODE)" }
}
function Invoke-Psql {
    param([string]$Database, [string[]]$Arguments)
    Invoke-Native docker (@("exec", $Container, "psql", "-X", "-q", "-v", "ON_ERROR_STOP=1",
        "-U", "postgres", "-d", $Database) + $Arguments)
}

if (-not (Test-Path $EnvFile)) { throw "No .env at $EnvFile" }
if (-not (Select-String -Path $EnvFile -Pattern '^WORK_POSTGRES_PASSWORD=.+' -Quiet)) {
    throw "Set WORK_POSTGRES_PASSWORD in $EnvFile first."
}

$Tmp = Join-Path ([IO.Path]::GetTempPath()) ("bbrestore_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $Tmp | Out-Null
try {
    # 1. Find the frozen dump (never the raw dump under raw\).
    if (-not $Dump) {
        foreach ($candidate in @(
                (Join-Path $BbData $DumpName),
                (Join-Path $HOME "Downloads\brandbridge_image_v1\$DumpName"),
                (Join-Path $HOME "Downloads\brandbridge_freeze\$DumpName"))) {
            if (Test-Path $candidate) { $Dump = $candidate; break }
        }
    }
    if (-not $Dump) {
        Write-Host "No local $DumpName; copying it out of the $FreezeContainer container."
        $Dump = Join-Path $Tmp $DumpName
        Invoke-Native docker @("cp", "${FreezeContainer}:/opt/brandbridge/data/$DumpName", $Dump)
    }
    if ($Dump -match '[\\/]raw[\\/]' -or $Dump -match 'brandbridge_raw_') {
        throw "Refusing the raw dump $Dump : use $DumpName."
    }
    $actual = (Get-FileHash -Algorithm SHA256 $Dump).Hash.ToLower()
    if ($actual -ne $DumpSha256) { throw "sha256 of $Dump is $actual, expected $DumpSha256" }
    Write-Host "Dump: $Dump (sha256 ok)"

    foreach ($f in @("parquet/clamp_t0.sql", "splits/splits_v1.json", "splits/train.csv",
            "splits/validation.csv", "splits/test.csv")) {
        if (-not (Test-Path (Join-Path $BbData $f))) { throw "Missing $BbData/$f (set BB_DATA)" }
    }

    # 2. Start brandbridge-work and wait until it accepts connections.
    Invoke-Native docker @("compose", "--env-file", $EnvFile, "-f", $ComposeFile, "up", "-d")
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        & docker exec $Container pg_isready -q -U postgres -d brandbridge
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) { throw "$Container did not become ready" }

    $already = (& docker exec $Container psql -X -q -At -U postgres -d brandbridge -c `
            "SELECT to_regclass('public.alembic_version') IS NOT NULL").Trim()
    if ($already -eq "t") {
        if (-not $Reset) { throw "brandbridge-work already holds a restore. Re-run with -Reset to recreate it." }
        Write-Host "Resetting the brandbridge database inside $Container."
        Invoke-Psql "postgres" @("-c", "DROP DATABASE brandbridge WITH (FORCE)")
        Invoke-Psql "postgres" @("-c", "CREATE DATABASE brandbridge")
    }

    # 3. Copy the dump, SQL and split files into the container.
    Invoke-Native docker @("exec", $Container, "rm", "-rf", "/tmp/bbrestore")
    Invoke-Native docker @("exec", $Container, "mkdir", "-p", "/tmp/bbrestore/parquet", "/tmp/bbrestore/splits")
    Invoke-Native docker @("cp", $Dump, "${Container}:/tmp/bbrestore/$DumpName")
    Invoke-Native docker @("cp", (Join-Path $BbData "parquet/clamp_t0.sql"), "${Container}:/tmp/bbrestore/parquet/clamp_t0.sql")
    foreach ($f in @("splits_v1.json", "train.csv", "validation.csv", "test.csv")) {
        Invoke-Native docker @("cp", (Join-Path $BbData "splits/$f"), "${Container}:/tmp/bbrestore/splits/$f")
    }
    Invoke-Native docker @("cp", (Join-Path $Root "scripts/work_db/."), "${Container}:/tmp/bbrestore/sql/")

    # 4. Roles + pgvector, restore (skipping the dump's own CREATE SCHEMA public), clamp, splits, work_meta.
    Invoke-Psql "brandbridge" @("-f", "/tmp/bbrestore/sql/00_prepare.sql")
    Invoke-Native docker @("exec", $Container, "bash", "-c",
        "pg_restore -l /tmp/bbrestore/$DumpName | grep -v ' SCHEMA - public ' > /tmp/bbrestore/restore.list")
    Invoke-Native docker @("exec", $Container, "pg_restore", "-U", "postgres", "-d", "brandbridge",
        "--no-owner", "--no-privileges", "--exit-on-error", "-L", "/tmp/bbrestore/restore.list",
        "/tmp/bbrestore/$DumpName")
    Invoke-Psql "brandbridge" @("-f", "/tmp/bbrestore/parquet/clamp_t0.sql")
    Invoke-Psql "brandbridge" @("-f", "/tmp/bbrestore/sql/30_splits.sql")
    Invoke-Psql "brandbridge" @("-f", "/tmp/bbrestore/sql/40_work_meta.sql")
    Invoke-Psql "brandbridge" @("-c", "ANALYZE")

    # 5. Verify against the freeze.
    $report = & docker exec $Container psql -X -q -v ON_ERROR_STOP=1 -U postgres -d brandbridge `
        -f /tmp/bbrestore/sql/90_verify.sql
    & docker exec $Container rm -rf /tmp/bbrestore | Out-Null
    $report | ForEach-Object { Write-Host $_ }
    if ($report | Where-Object { $_ -like "FAIL*" }) { throw "Work database does NOT match the freeze." }
    Write-Host "Work database restored and verified."
}
finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}
