param(
    [string]$ContainerName = "mtt-migration-rollback-check"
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
    $initialHead = (& $alembic -c $alembicConfig current) -join "`n"
    if ($LASTEXITCODE -ne 0 -or $initialHead -notmatch '0007') {
        throw "La migración inicial no alcanzó la revisión 0007: $initialHead"
    }

    & $alembic -c $alembicConfig downgrade -1
    $rolledBack = (& $alembic -c $alembicConfig current) -join "`n"
    if ($LASTEXITCODE -ne 0 -or $rolledBack -notmatch '0006') {
        throw "El rollback no alcanzó la revisión 0006: $rolledBack"
    }

    & $alembic -c $alembicConfig upgrade head
    $restoredHead = (& $alembic -c $alembicConfig current) -join "`n"
    if ($LASTEXITCODE -ne 0 -or $restoredHead -notmatch '0007') {
        throw "La reaplicación no alcanzó de nuevo la revisión 0007: $restoredHead"
    }

    [ordered]@{
        result = "ok"
        initial_head = $initialHead.Trim()
        rolled_back_to = $rolledBack.Trim()
        restored_head = $restoredHead.Trim()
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
