param(
    [string]$ContainerName = "mtt-backup-restore-check"
)

$ErrorActionPreference = "Stop"
$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$alembic = Join-Path $repositoryRoot ".venv\Scripts\alembic.exe"
$alembicConfig = Join-Path $repositoryRoot "infrastructure\migrations\alembic.ini"
$postgresImage = "postgres:16-alpine@sha256:cf78e76683b9ca8c5733cbbdce6c9262b45b6767934dd0a95e671f9a0fc20685"
$previousDatabaseUrl = $env:MTT_DATABASE_URL

if (-not (Test-Path -LiteralPath $alembic)) {
    throw "No se encuentra Alembic en $alembic. Cree primero el entorno .venv."
}

$existing = docker ps -a --filter "name=^/$ContainerName$" --format "{{.Names}}"
if ($existing) {
    throw "Ya existe un contenedor llamado $ContainerName; no se modificará."
}

try {
    docker run --detach --name $ContainerName `
        --env POSTGRES_USER=mtt `
        --env POSTGRES_PASSWORD=mtt `
        --env POSTGRES_DB=mtt `
        --publish "127.0.0.1::5432" `
        $postgresImage | Out-Null

    $ready = $false
    foreach ($attempt in 1..30) {
        docker exec $ContainerName pg_isready --username mtt --dbname mtt *> $null
        if ($LASTEXITCODE -eq 0) {
            $ready = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) {
        throw "PostgreSQL no quedó listo en 30 segundos."
    }

    $mapping = docker port $ContainerName 5432/tcp
    if ($mapping -notmatch ':(\d+)$') {
        throw "No se pudo determinar el puerto efímero de PostgreSQL: $mapping"
    }
    $port = $Matches[1]
    $env:MTT_DATABASE_URL = "postgresql+asyncpg://mtt:mtt@127.0.0.1:$port/mtt"
    & $alembic -c $alembicConfig upgrade head
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo crear el esquema de prueba."
    }

    $userId = "11111111-1111-1111-1111-111111111111"
    $projectId = "22222222-2222-2222-2222-222222222222"
    $markerSql = @"
INSERT INTO users (id, email, password_hash)
VALUES ('$userId', 'restore-check@example.invalid', 'not-a-real-hash');
INSERT INTO projects (id, owner_id, title, status, settings)
VALUES ('$projectId', '$userId', 'restore-marker', 'active', '{"rights_confirmed": true}');
"@
    docker exec $ContainerName psql --username mtt --dbname mtt --set ON_ERROR_STOP=1 `
        --command $markerSql | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo insertar el marcador de restauración."
    }

    docker exec $ContainerName pg_dump --username mtt --dbname mtt --format custom `
        --file /tmp/mtt-backup.dump
    if ($LASTEXITCODE -ne 0) {
        throw "pg_dump falló."
    }

    $restoreTimer = [System.Diagnostics.Stopwatch]::StartNew()
    docker exec $ContainerName psql --username mtt --dbname mtt --set ON_ERROR_STOP=1 `
        --command "DROP SCHEMA public CASCADE; CREATE SCHEMA public;" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo vaciar el esquema para el simulacro."
    }
    docker exec $ContainerName pg_restore --username mtt --dbname mtt --no-owner `
        /tmp/mtt-backup.dump
    if ($LASTEXITCODE -ne 0) {
        throw "pg_restore falló."
    }
    $restoredCount = docker exec $ContainerName psql --username mtt --dbname mtt `
        --tuples-only --no-align `
        --command "SELECT count(*) FROM projects WHERE id = '$projectId';"
    $restoreTimer.Stop()
    if ($LASTEXITCODE -ne 0 -or $restoredCount.Trim() -ne "1") {
        throw "El marcador no apareció después del restore: $restoredCount"
    }

    [ordered]@{
        result = "ok"
        schema_revision = "0007"
        marker_rows_before = 1
        marker_rows_after = [int]$restoredCount.Trim()
        rpo_rows_lost = 0
        rto_seconds = [math]::Round($restoreTimer.Elapsed.TotalSeconds, 3)
        backup_format = "pg_dump-custom"
        persistent_volume = $false
    } | ConvertTo-Json
}
finally {
    if ($null -eq $previousDatabaseUrl) {
        Remove-Item Env:MTT_DATABASE_URL -ErrorAction SilentlyContinue
    }
    else {
        $env:MTT_DATABASE_URL = $previousDatabaseUrl
    }
    docker rm --force $ContainerName *> $null
}
