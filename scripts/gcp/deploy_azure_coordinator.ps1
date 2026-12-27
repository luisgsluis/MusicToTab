[CmdletBinding()]
param(
    [ValidateSet('Build', 'Deploy', 'Activate', 'All')]
    [string]$Mode = 'All',
    [string]$ReleaseTag = (Get-Date -Format 'yyyyMMdd-HHmmss'),
    [string]$ResourceGroup = 'musictotab',
    [string]$AcrName = 'mtt65tlvuvp',
    [string]$AppServicePlan = 'asp-musictotab',
    [string]$CoordinatorApp = 'app-mtt-coordinator-65tlvuvp',
    [string]$ApiApp = 'app-mtt-api-65tlvuvp',
    [string]$LegacyComputeFunctionApp = 'func-mtt-65tlvuvp',
    [string]$StorageAccount = 'mttart65tlvuvp',
    [string]$KeyVault = 'kv-mtt-65tlvuvp',
    [string]$GcpProjectId = 'musictotab-gpu-jgsl-20260830'
)

$ErrorActionPreference = 'Stop'
$Workspace = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$StatePath = Join-Path $Workspace '.gcp-deployment.json'
$Image = "$AcrName.azurecr.io/mtt-remote-coordinator:$ReleaseTag"
$Gcloud = "$env:LOCALAPPDATA\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
$AzPowerShell = 'C:\Program Files\Microsoft SDKs\Azure\CLI2\wbin\azps.ps1'

function Assert-LastExit([string]$Message) {
    if ($LASTEXITCODE -ne 0) { throw $Message }
}

function Build-Coordinator {
    $ContextRoot = Join-Path $Workspace ".codex-tmp\acr-coordinator-$([guid]::NewGuid().ToString('N'))"
    $SafeRoot = [IO.Path]::GetFullPath((Join-Path $Workspace '.codex-tmp'))
    $ResolvedContext = [IO.Path]::GetFullPath($ContextRoot)
    if (-not $ResolvedContext.StartsWith($SafeRoot + [IO.Path]::DirectorySeparatorChar)) {
        throw 'El contexto temporal del coordinador queda fuera de .codex-tmp.'
    }
    New-Item -ItemType Directory -Path $ContextRoot -Force | Out-Null
    try {
        Copy-Item (Join-Path $Workspace 'pyproject.toml') $ContextRoot
        Copy-Item (Join-Path $Workspace 'uv.lock') $ContextRoot
        foreach ($relative in @('packages', 'apps\api', 'services\orchestrator')) {
            $destination = Join-Path $ContextRoot $relative
            New-Item -ItemType Directory -Path (Split-Path $destination -Parent) -Force |
                Out-Null
            Copy-Item (Join-Path $Workspace $relative) $destination -Recurse
        }
        az acr build `
            --registry $AcrName `
            --image "mtt-remote-coordinator:$ReleaseTag" `
            --file services/orchestrator/Dockerfile.remote-coordinator `
            $ContextRoot
        Assert-LastExit 'No se pudo compilar el coordinador Azure.'
    }
    finally {
        if (Test-Path -LiteralPath $ResolvedContext) {
            Remove-Item -LiteralPath $ResolvedContext -Recurse -Force
        }
    }
}

function Get-AppSetting([object[]]$Settings, [string]$Name) {
    $item = $Settings | Where-Object name -EQ $Name | Select-Object -First 1
    if (-not $item -or -not $item.value) { throw "Falta el app setting $Name en $ApiApp" }
    return [string]$item.value
}

function Deploy-Coordinator {
    if (-not (Test-Path -LiteralPath $StatePath)) {
        throw 'Falta .gcp-deployment.json; despliega primero los servicios Cloud Run.'
    }
    $gcp = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
    $mediumUrl = if ($gcp.muscriptor_medium_url) {
        [string]$gcp.muscriptor_medium_url
    } else {
        [string]$gcp.muscriptor_url
    }
    if (-not $gcp.separation_url -or -not $mediumUrl) {
        throw 'El estado GCP no contiene las URLs de separación y MuScriptor medium.'
    }
    $remoteToken = (& $Gcloud secrets versions access latest --secret mtt-remote-gpu-token --project $GcpProjectId).Trim()
    Assert-LastExit 'No se pudo leer el secreto de servicio generado en Google Cloud.'
    if ($remoteToken.Length -lt 24) { throw 'El secreto remoto no es válido.' }

    $apiSettings = az webapp config appsettings list -g $ResourceGroup -n $ApiApp | ConvertFrom-Json
    Assert-LastExit 'No se pudieron leer los app settings de la API.'
    $databaseUrl = Get-AppSetting $apiSettings 'MTT_DATABASE_URL'
    $computeToken = Get-AppSetting $apiSettings 'MTT_COMPUTE_CONTROL_TOKEN'
    $storageUrl = Get-AppSetting $apiSettings 'MTT_AZURE_STORAGE_ACCOUNT_URL'
    $storageContainer = Get-AppSetting $apiSettings 'MTT_AZURE_STORAGE_CONTAINER'
    $apiHost = az webapp show -g $ResourceGroup -n $ApiApp --query defaultHostName -o tsv
    Assert-LastExit 'No se pudo resolver la URL de la API.'

    $exists = az webapp show -g $ResourceGroup -n $CoordinatorApp --query name -o tsv 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $exists) {
        az webapp create `
            -g $ResourceGroup `
            -p $AppServicePlan `
            -n $CoordinatorApp `
            --deployment-container-image-name $Image `
            -o none
        Assert-LastExit 'No se pudo crear el App Service del coordinador.'
    }

    $principalId = az webapp identity assign -g $ResourceGroup -n $CoordinatorApp --query principalId -o tsv
    Assert-LastExit 'No se pudo asignar identidad al coordinador.'
    $acrId = az acr show -g $ResourceGroup -n $AcrName --query id -o tsv
    $storageId = az storage account show -g $ResourceGroup -n $StorageAccount --query id -o tsv
    $vaultId = az keyvault show -g $ResourceGroup -n $KeyVault --query id -o tsv
    foreach ($role in @(
        @{ Scope = $acrId; Name = 'AcrPull' },
        @{ Scope = $storageId; Name = 'Storage Blob Data Contributor' },
        @{ Scope = $vaultId; Name = 'Key Vault Secrets User' }
    )) {
        az role assignment create `
            --assignee-object-id $principalId `
            --assignee-principal-type ServicePrincipal `
            --role $role.Name `
            --scope $role.Scope `
            -o none 2>$null
        if ($LASTEXITCODE -ne 0) {
            $existingRole = az role assignment list `
                --assignee $principalId `
                --scope $role.Scope `
                --query "[?roleDefinitionName=='$($role.Name)'].id | [0]" `
                -o tsv
            if (-not $existingRole) { throw "No se pudo asignar $($role.Name)" }
        }
    }

    az webapp config container set `
        -g $ResourceGroup `
        -n $CoordinatorApp `
        --container-image-name $Image `
        --container-registry-url "https://$AcrName.azurecr.io" `
        --enable-app-service-storage false `
        -o none
    Assert-LastExit 'No se pudo configurar la imagen del coordinador.'

    az webapp config set `
        -g $ResourceGroup `
        -n $CoordinatorApp `
        --acr-use-identity true `
        --acr-identity '[system]' `
        --always-on true `
        -o none
    Assert-LastExit 'No se pudo configurar la identidad ACR del coordinador.'

    $settings = @(
        'PORT=8000',
        'WEBSITES_PORT=8000',
        'WEBSITES_ENABLE_APP_SERVICE_STORAGE=false',
        'MTT_ENVIRONMENT=test',
        "MTT_DATABASE_URL=$databaseUrl",
        'MTT_QUEUE_BACKEND=database',
        'MTT_STORAGE_BACKEND=azure_blob',
        "MTT_AZURE_STORAGE_ACCOUNT_URL=$storageUrl",
        "MTT_AZURE_STORAGE_CONTAINER=$storageContainer",
        'MTT_RETENTION_DERIVED_DAYS=30',
        'MTT_QUALITY_PROFILE_ENABLED=true',
        'MTT_DEFAULT_SEPARATION_PROFILE=quality',
        'MTT_COMPUTE_BACKEND=cuda',
        'MTT_COMPUTE_CONTROL_BACKEND=serverless',
        "MTT_COMPUTE_CONTROL_TOKEN=$computeToken",
        "MTT_COMPUTE_STATUS_URL=https://$apiHost/v1/system/compute-status",
        'MTT_MUSCRIPTOR_ENABLED=true',
        "MTT_MUSCRIPTOR_BASE_URL=$mediumUrl",
        'MTT_MUSCRIPTOR_DEVICE=cuda',
        'MTT_MUSCRIPTOR_CAPABILITY_PROBE_ENABLED=false',
        "MTT_REMOTE_SEPARATION_BASE_URL=$($gcp.separation_url)",
        "MTT_REMOTE_GPU_TOKEN=$remoteToken",
        'MTT_WORKER_PREWARM_MODE=none',
        'MTT_WORKER_CAPABILITY_PROBE_ENABLED=false',
        'MTT_DATABASE_WORKER_JOB_FILTER=all',
        'MTT_WORKER_MAX_JOBS=1',
        'MTT_WORKER_STAGE_STALE_SECONDS=180',
        'MTT_WORK_DIR=/tmp/mtt-work'
    )
    $settingsDocument = [ordered]@{}
    foreach ($setting in $settings) {
        $separator = $setting.IndexOf('=')
        if ($separator -lt 1) { throw "App setting no válido: $setting" }
        $settingsDocument[$setting.Substring(0, $separator)] = $setting.Substring($separator + 1)
    }
    $settingsFile = Join-Path `
        ([IO.Path]::GetTempPath()) `
        "mtt-coordinator-settings-$([guid]::NewGuid().ToString('N')).json"
    try {
        [IO.File]::WriteAllText(
            $settingsFile,
            ($settingsDocument | ConvertTo-Json -Depth 3),
            [Text.UTF8Encoding]::new($false)
        )
        & $AzPowerShell webapp config appsettings set `
            -g $ResourceGroup `
            -n $CoordinatorApp `
            --settings "@$settingsFile" `
            -o none
        Assert-LastExit 'No se pudieron configurar los app settings del coordinador.'
    }
    finally {
        if (Test-Path -LiteralPath $settingsFile) {
            Remove-Item -LiteralPath $settingsFile -Force
        }
    }
    az webapp restart -g $ResourceGroup -n $CoordinatorApp -o none
    Assert-LastExit 'No se pudo reiniciar el coordinador.'
}

function Activate-RemoteGpu {
    if (-not (Test-Path -LiteralPath $StatePath)) {
        throw 'Falta .gcp-deployment.json; despliega primero los servicios Cloud Run.'
    }
    $gcp = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
    $mediumUrl = if ($gcp.muscriptor_medium_url) {
        [string]$gcp.muscriptor_medium_url
    } else {
        [string]$gcp.muscriptor_url
    }
    if (-not $mediumUrl) {
        throw 'Falta el endpoint MuScriptor medium en .gcp-deployment.json.'
    }
    az webapp config appsettings set `
        -g $ResourceGroup `
        -n $ApiApp `
        --settings `
            MTT_COMPUTE_CONTROL_BACKEND=serverless `
            MTT_COMPUTE_CONTROL_URL= `
            MTT_MUSCRIPTOR_CAPABILITY_PROBE_ENABLED=false `
            MTT_MUSCRIPTOR_BASE_URL=$mediumUrl `
        -o none
    Assert-LastExit 'No se pudo activar el backend serverless en la API.'
    az webapp restart -g $ResourceGroup -n $ApiApp -o none
    Assert-LastExit 'No se pudo reiniciar la API.'
    az functionapp stop -g $ResourceGroup -n $LegacyComputeFunctionApp -o none
    Assert-LastExit 'No se pudo detener el reconciliador heredado de la VM Azure.'
}

if ($Mode -in @('Build', 'All')) { Build-Coordinator }
if ($Mode -in @('Deploy', 'All')) { Deploy-Coordinator }
if ($Mode -in @('Activate', 'All')) { Activate-RemoteGpu }
