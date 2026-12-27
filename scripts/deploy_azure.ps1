#Requires -Version 7.0

[CmdletBinding()]
param(
    [ValidateSet('Auto', 'AppService', 'Gpu', 'All')]
    [string]$Scope = 'Auto',

    [ValidatePattern('^[a-z0-9][a-z0-9._-]{0,127}$')]
    [string]$ReleaseTag = (Get-Date -Format 'yyyyMMdd-HHmmss'),

    [switch]$DryRun,
    [switch]$RecordVerifiedState,

    [string]$SubscriptionId = 'f1613d01-b40d-4d5e-af7d-56e604a8a7f2',
    [string]$ResourceGroup = 'musictotab',
    [string]$Location = 'spaincentral',
    [string]$AcrName = 'mtt65tlvuvp',
    [string]$ApiAppName = 'app-mtt-api-65tlvuvp',
    [string]$WebAppName = 'app-mtt-web-65tlvuvp',
    [string]$ControllerAppName = 'func-mtt-65tlvuvp',
    [string]$GpuVmName = 'vm-musictotab-gpu',
    [string]$GoogleClientId = $env:MTT_GOOGLE_CLIENT_ID
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$workspace = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$acrServer = "$AcrName.azurecr.io"
$apiUrl = "https://$ApiAppName.azurewebsites.net"
$webUrl = "https://$WebAppName.azurewebsites.net"
$statePath = Join-Path $workspace '.azure-local/deploy-state.json'

function Write-Step([string]$Message) {
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

function Invoke-AzCli {
    param(
        [Parameter(Mandatory)]
        [string[]]$Arguments,
        [switch]$AllowFailure
    )

    $output = @(& az @Arguments)
    $exitCode = $LASTEXITCODE
    $text = (($output | ForEach-Object { [string]$_ }) -join "`n").Trim()
    if ($exitCode -ne 0 -and -not $AllowFailure) {
        throw "Azure CLI failed ($exitCode): az $($Arguments -join ' ')`n$text"
    }
    [pscustomobject]@{
        ExitCode = $exitCode
        Output = $text
    }
}

function Get-RelativePath([string]$Path) {
    [IO.Path]::GetRelativePath($workspace, $Path).Replace('\', '/')
}

function Get-ScopeHash {
    param([Parameter(Mandatory)][string[]]$Items)

    $files = foreach ($item in $Items) {
        $path = Join-Path $workspace $item
        if (Test-Path -LiteralPath $path -PathType Leaf) {
            Get-Item -LiteralPath $path
        }
        elseif (Test-Path -LiteralPath $path -PathType Container) {
            Get-ChildItem -LiteralPath $path -File -Recurse -Force | Where-Object {
                $_.FullName -notmatch '[\\/](node_modules|\.next[^\\/]*|__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache)[\\/]'
            }
        }
    }
    $entries = foreach ($file in ($files | Sort-Object FullName -Unique)) {
        '{0}|{1}' -f (Get-RelativePath $file.FullName), (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
    }
    $payload = [Text.Encoding]::UTF8.GetBytes(($entries -join "`n"))
    [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($payload)).ToLowerInvariant()
}

function Get-CurrentHashes {
    $shared = @('pyproject.toml', 'uv.lock', 'packages/core', 'packages/music-schema', 'packages/observability')
    [ordered]@{
        # La API genera MusicXML/PDF bajo demanda; los cambios del motor de notación también
        # requieren renovar su imagen, aunque no haya cambiado ningún fichero bajo apps/api.
        api = Get-ScopeHash (@('apps/api', 'infrastructure/migrations', 'packages/notation-engine') + $shared)
        web = Get-ScopeHash @('apps/web')
        gpu = Get-ScopeHash (@('services/orchestrator', 'packages/model-adapters', 'packages/notation-engine') + $shared)
    }
}

function Read-DeploymentState {
    if (-not (Test-Path -LiteralPath $statePath)) {
        return $null
    }
    try {
        Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    }
    catch {
        Write-Warning "Ignoring invalid deployment state at ${statePath}: $($_.Exception.Message)"
        $null
    }
}

function Save-DeploymentState(
    [hashtable]$Hashes,
    [object]$PreviousState = $null,
    [bool]$ApiDeployed = $true,
    [bool]$WebDeployed = $true,
    [bool]$GpuDeployed = $true
) {
    $directory = Split-Path $statePath -Parent
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
    $apiImage = "$acrServer/mtt-api:$ReleaseTag"
    $webImage = "$acrServer/mtt-web:$ReleaseTag"
    $separationImage = "$acrServer/mtt-worker-separation:$ReleaseTag"
    $muscriptorImage = "$acrServer/mtt-worker-muscriptor-bridge:$ReleaseTag"
    if ($PreviousState -and $PreviousState.images) {
        if (-not $ApiDeployed) { $apiImage = [string]$PreviousState.images.api }
        if (-not $WebDeployed) { $webImage = [string]$PreviousState.images.web }
        if (-not $GpuDeployed) {
            $separationImage = [string]$PreviousState.images.separation
            $muscriptorImage = [string]$PreviousState.images.muscriptor_bridge
        }
    }
    [ordered]@{
        schema_version = 2
        release_tag = $ReleaseTag
        deployed_at = (Get-Date).ToUniversalTime().ToString('o')
        subscription_id = $SubscriptionId
        resource_group = $ResourceGroup
        hashes = $Hashes
        images = [ordered]@{
            api = $apiImage
            web = $webImage
            separation = $separationImage
            muscriptor_bridge = $muscriptorImage
        }
    } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $statePath -Encoding utf8
}

function Assert-AzureContext {
    if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
        throw 'Azure CLI (az) is not available.'
    }
    Invoke-AzCli @('account', 'set', '--subscription', $SubscriptionId) | Out-Null
    $account = (Invoke-AzCli @('account', 'show', '-o', 'json')).Output | ConvertFrom-Json
    if ($account.id -ne $SubscriptionId) {
        throw "Unexpected Azure subscription: $($account.id)"
    }
}

function New-CleanBuildContext {
    $contextRoot = Join-Path $workspace '.codex-tmp'
    New-Item -ItemType Directory -Path $contextRoot -Force | Out-Null
    $context = Join-Path $contextRoot ("azure-deploy-{0}-{1}" -f $ReleaseTag, ([guid]::NewGuid().ToString('N').Substring(0, 8)))
    New-Item -ItemType Directory -Path $context | Out-Null

    $excluded = @(
        (Join-Path $workspace '.git'),
        (Join-Path $workspace '.azure-local'),
        (Join-Path $workspace '.venv'),
        (Join-Path $workspace '.codex-tmp'),
        (Join-Path $workspace '.pytest_cache'),
        (Join-Path $workspace '.mypy_cache'),
        (Join-Path $workspace '.ruff_cache'),
        (Join-Path $workspace 'data'),
        (Join-Path $workspace 'docs'),
        (Join-Path $workspace 'tests'),
        (Join-Path $workspace 'apps/web/node_modules')
    )
    $excluded += Get-ChildItem -LiteralPath $workspace -Directory -Force | Where-Object {
        $_.Name -like '.test-tmp-*' -or $_.Name -like 'acr-phase0-*'
    } | ForEach-Object FullName
    $excluded += Get-ChildItem -LiteralPath (Join-Path $workspace 'apps/web') -Directory -Force | Where-Object {
        $_.Name -like '.next*'
    } | ForEach-Object FullName

    $arguments = @($workspace, $context, '/E', '/XJ', '/R:1', '/W:1', '/NFL', '/NDL', '/NJH', '/NJS', '/NP', '/XD')
    $arguments += $excluded
    $arguments += @('/XF', '.env', '*.log')
    & robocopy @arguments | Out-Null
    if ($LASTEXITCODE -gt 7) {
        throw "Robocopy failed while creating the clean build context (exit $LASTEXITCODE)."
    }

    $bytes = (Get-ChildItem -LiteralPath $context -File -Recurse | Measure-Object Length -Sum).Sum
    if ($bytes -gt 100MB) {
        throw "Clean build context is unexpectedly large: $([math]::Round($bytes / 1MB, 1)) MiB."
    }
    Write-Host "Build context: $([math]::Round($bytes / 1MB, 1)) MiB"
    $context
}

function Remove-CleanBuildContext([string]$Context) {
    if (-not $Context -or -not (Test-Path -LiteralPath $Context)) {
        return
    }
    $allowedRoot = [IO.Path]::GetFullPath((Join-Path $workspace '.codex-tmp')) + [IO.Path]::DirectorySeparatorChar
    $resolved = [IO.Path]::GetFullPath($Context)
    if (-not $resolved.StartsWith($allowedRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to remove an unsafe build context: $resolved"
    }
    Remove-Item -LiteralPath $resolved -Recurse -Force
}

function Start-AcrBuild {
    param(
        [string]$Repository,
        [string]$Dockerfile,
        [string]$Context,
        [string[]]$BuildArguments = @()
    )
    $knownRuns = @{}
    $recentJson = (Invoke-AzCli @(
        'acr', 'task', 'list-runs', '-r', $AcrName, '--top', '20',
        '--query', '[].runId', '-o', 'json'
    )).Output
    if ($recentJson) {
        foreach ($knownId in @($recentJson | ConvertFrom-Json)) {
            $knownRuns[[string]$knownId] = $true
        }
    }
    $arguments = @('acr', 'build', '-r', $AcrName, '-t', "${Repository}:$ReleaseTag", '-f', $Dockerfile)
    foreach ($buildArgument in $BuildArguments) {
        $arguments += @('--build-arg', $buildArgument)
    }
    $arguments += @('--no-wait', $Context, '--query', 'id', '-o', 'tsv')
    $runId = (Invoke-AzCli $arguments).Output.Trim()
    if ($runId.Contains('/')) { $runId = $runId.Split('/')[-1] }
    # Algunas versiones de Azure CLI escriben «Queued a build with ID» sólo en stderr cuando se
    # usa --no-wait. Recuperamos de forma acotada el QuickRun nuevo en lugar de lanzar otro build.
    if (-not $runId) {
        for ($attempt = 1; $attempt -le 10 -and -not $runId; $attempt++) {
            $newRunsJson = (Invoke-AzCli @(
                'acr', 'task', 'list-runs', '-r', $AcrName, '--top', '20',
                '--query', '[].runId', '-o', 'json'
            )).Output
            if ($newRunsJson) {
                $runId = @($newRunsJson | ConvertFrom-Json) |
                    Where-Object { -not $knownRuns.ContainsKey([string]$_) } |
                    Select-Object -First 1
                $runId = [string]$runId
            }
            if (-not $runId) { Start-Sleep -Seconds 2 }
        }
    }
    if (-not $runId) {
        throw "ACR did not return a run id for $Repository."
    }
    Write-Host "Queued $Repository as ACR run $runId"
    $runId
}

function Test-AcrImage([string]$Repository) {
    $result = Invoke-AzCli -Arguments @(
        'acr', 'repository', 'show', '-n', $AcrName,
        '--image', "${Repository}:$ReleaseTag", '--query', 'name', '-o', 'tsv'
    ) -AllowFailure
    $result.ExitCode -eq 0
}

function Wait-AcrBuilds([hashtable]$Runs) {
    $deadline = (Get-Date).AddMinutes(45)
    $pending = [Collections.Generic.HashSet[string]]::new([string[]]$Runs.Keys)
    while ($pending.Count -gt 0) {
        foreach ($name in @($pending)) {
            $status = (Invoke-AzCli @('acr', 'task', 'show-run', '-r', $AcrName, '--run-id', $Runs[$name], '--query', 'status', '-o', 'tsv')).Output.Trim()
            Write-Host ("ACR {0,-20} {1}" -f $name, $status)
            if ($status -eq 'Succeeded') {
                $pending.Remove($name) | Out-Null
            }
            elseif ($status -in @('Failed', 'Canceled', 'Timeout', 'Error')) {
                throw "ACR build $name ($($Runs[$name])) finished with status $status."
            }
        }
        if ($pending.Count -eq 0) { break }
        if ((Get-Date) -ge $deadline) {
            throw "Timed out waiting for ACR builds: $($pending -join ', ')"
        }
        Start-Sleep -Seconds 15
    }
}

function Get-WebAppImage([string]$Name) {
    $settings = (Invoke-AzCli @('webapp', 'config', 'container', 'show', '-g', $ResourceGroup, '-n', $Name, '-o', 'json')).Output | ConvertFrom-Json
    $value = (@($settings) | Where-Object name -eq 'DOCKER_CUSTOM_IMAGE_NAME').value
    ([string]$value) -replace '^DOCKER\|', ''
}

function Set-WebAppImage([string]$Name, [string]$Image) {
    Invoke-AzCli @(
        'webapp', 'config', 'container', 'set', '-g', $ResourceGroup, '-n', $Name,
        '--container-image-name', $Image, '--container-registry-url', "https://$acrServer", '-o', 'none'
    ) | Out-Null
    Invoke-AzCli @('webapp', 'restart', '-g', $ResourceGroup, '-n', $Name) | Out-Null
}

function Wait-Http([string]$Uri, [int]$Attempts = 24) {
    for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
        try {
            $response = Invoke-WebRequest -Uri $Uri -UseBasicParsing -TimeoutSec 20
            if ($response.StatusCode -eq 200) {
                Write-Host "HTTP 200: $Uri"
                return
            }
        }
        catch {
            Write-Host "Waiting for $Uri ($attempt/$Attempts): $($_.Exception.Message)"
        }
        Start-Sleep -Seconds 5
    }
    throw "Endpoint did not become healthy: $Uri"
}

function Get-VmPowerState {
    $view = (Invoke-AzCli @('vm', 'get-instance-view', '-g', $ResourceGroup, '-n', $GpuVmName, '-o', 'json')).Output | ConvertFrom-Json
    $status = @($view.instanceView.statuses) | Where-Object { $_.code -like 'PowerState/*' } | Select-Object -First 1
    [string]$status.code
}

function Deploy-GpuRuntime {
    $initialPowerState = Get-VmPowerState
    if ($initialPowerState -ne 'PowerState/deallocated') {
        throw "GPU maintenance requires a deallocated VM, but $GpuVmName is $initialPowerState."
    }
    $controllerState = (Invoke-AzCli @('functionapp', 'show', '-g', $ResourceGroup, '-n', $ControllerAppName, '--query', 'state', '-o', 'tsv')).Output.Trim()
    $controllerWasRunning = $controllerState -eq 'Running'
    $vmStarted = $false
    $remoteScript = $null

    try {
        if ($controllerWasRunning) {
            Write-Step 'Pausing the elastic controller for GPU maintenance'
            Invoke-AzCli @('functionapp', 'stop', '-g', $ResourceGroup, '-n', $ControllerAppName) | Out-Null
            Start-Sleep -Seconds 10
        }

        Write-Step 'Starting the GPU VM for maintenance'
        Invoke-AzCli @('vm', 'start', '-g', $ResourceGroup, '-n', $GpuVmName) | Out-Null
        $vmStarted = $true
        if ((Get-VmPowerState) -ne 'PowerState/running') {
            throw 'GPU VM did not reach PowerState/running.'
        }

        $templatePath = Join-Path $workspace 'scripts/azure/update_gpu_runtime.sh'
        $scriptText = Get-Content -LiteralPath $templatePath -Raw
        $scriptText = $scriptText.Replace('__RELEASE_TAG__', $ReleaseTag).Replace('__ACR_NAME__', $AcrName).Replace('__ACR_SERVER__', $acrServer)
        $remoteScript = Join-Path (Join-Path $workspace '.codex-tmp') "gpu-runtime-$ReleaseTag-$([guid]::NewGuid().ToString('N').Substring(0, 8)).sh"
        $scriptText | Set-Content -LiteralPath $remoteScript -Encoding utf8NoBOM

        $suffix = [guid]::NewGuid().ToString('N').Substring(0, 6)
        $commandName = ("deploy-{0}-{1}" -f $ReleaseTag, $suffix)
        if ($commandName.Length -gt 80) { $commandName = $commandName.Substring(0, 80) }
        Write-Step "Preparing GPU runtime with Managed Run Command $commandName"
        Invoke-AzCli @(
            'vm', 'run-command', 'create', '-g', $ResourceGroup, '--vm-name', $GpuVmName,
            '--run-command-name', $commandName, '--location', $Location,
            '--script', "@$remoteScript", '--async-execution', 'true', '--timeout-in-seconds', '1800',
            '--tags', 'application=musictotab', 'purpose=deployment', "release=$ReleaseTag", '-o', 'none'
        ) | Out-Null

        $deadline = (Get-Date).AddMinutes(30)
        do {
            Start-Sleep -Seconds 10
            $run = (Invoke-AzCli @(
                'vm', 'run-command', 'show', '-g', $ResourceGroup, '--vm-name', $GpuVmName,
                '--run-command-name', $commandName, '--expand', 'instanceView', '-o', 'json'
            )).Output | ConvertFrom-Json
            $executionState = [string]$run.instanceView.executionState
            Write-Host "Managed Run Command: $executionState"
            if ($executionState -in @('Failed', 'Canceled', 'TimedOut')) {
                throw "GPU runtime deployment failed: $($run.instanceView.error)`n$($run.instanceView.output)"
            }
            if ((Get-Date) -ge $deadline) {
                throw 'Timed out waiting for the GPU runtime deployment.'
            }
        } while ($executionState -ne 'Succeeded')

        if ([int]$run.instanceView.exitCode -ne 0 -or -not ([string]$run.instanceView.output).Contains("RUNTIME_VERSION=$ReleaseTag")) {
            throw "GPU runtime validation failed: $($run.instanceView.error)`n$($run.instanceView.output)"
        }
        Write-Host $run.instanceView.output
    }
    finally {
        if ($vmStarted) {
            Write-Step 'Deallocating the GPU VM after maintenance'
            try { Invoke-AzCli @('vm', 'deallocate', '-g', $ResourceGroup, '-n', $GpuVmName) | Out-Null }
            catch { Write-Warning "Could not deallocate the GPU VM: $($_.Exception.Message)" }
        }
        if ($controllerWasRunning) {
            Write-Step 'Restarting the elastic controller'
            try { Invoke-AzCli @('functionapp', 'start', '-g', $ResourceGroup, '-n', $ControllerAppName) | Out-Null }
            catch { Write-Warning "Could not restart the elastic controller: $($_.Exception.Message)" }
        }
        if ($remoteScript -and (Test-Path -LiteralPath $remoteScript)) {
            Remove-Item -LiteralPath $remoteScript -Force
        }
    }
}

Push-Location $workspace
$buildContext = $null
try {
    Write-Step 'Calculating deployment scopes'
    $hashes = Get-CurrentHashes
    $previous = Read-DeploymentState
    $deployApi = $false
    $deployWeb = $false
    $deployGpu = $false

    switch ($Scope) {
        'AppService' { $deployApi = $true; $deployWeb = $true }
        'Gpu' { $deployGpu = $true }
        'All' { $deployApi = $true; $deployWeb = $true; $deployGpu = $true }
        'Auto' {
            if (-not $previous) {
                $deployApi = $true; $deployWeb = $true; $deployGpu = $true
            }
            else {
                $deployApi = [string]$previous.hashes.api -ne $hashes.api
                $deployWeb = [string]$previous.hashes.web -ne $hashes.web
                $deployGpu = [string]$previous.hashes.gpu -ne $hashes.gpu
            }
        }
    }

    Write-Host "Release: $ReleaseTag"
    Write-Host "API: $deployApi | Web: $deployWeb | GPU: $deployGpu"
    if ($DryRun) { return }

    Assert-AzureContext
    if ($RecordVerifiedState) {
        $apiImage = Get-WebAppImage $ApiAppName
        $webImage = Get-WebAppImage $WebAppName
        if ($apiImage -ne "$acrServer/mtt-api:$ReleaseTag" -or $webImage -ne "$acrServer/mtt-web:$ReleaseTag") {
            throw 'Active App Service images do not match the release being recorded.'
        }
        foreach ($repository in @('mtt-worker-separation', 'mtt-worker-muscriptor-bridge')) {
            Invoke-AzCli @('acr', 'repository', 'show', '-n', $AcrName, '--image', "${repository}:$ReleaseTag", '-o', 'none') | Out-Null
        }
        Save-DeploymentState $hashes $previous $true $true $true
        Write-Host "Recorded verified release $ReleaseTag in $statePath"
        return
    }

    if (-not ($deployApi -or $deployWeb -or $deployGpu)) {
        Write-Host 'No deployable changes were detected.' -ForegroundColor Green
        return
    }

    $buildContext = New-CleanBuildContext
    $runs = @{}
    if ($deployApi) {
        if (Test-AcrImage 'mtt-api') {
            Write-Host "Reusing existing mtt-api:$ReleaseTag"
        }
        else {
            $runs.api = Start-AcrBuild 'mtt-api' 'apps/api/Dockerfile.azure' $buildContext
        }
    }
    if ($deployWeb) {
        if (Test-AcrImage 'mtt-web') {
            Write-Host "Reusing existing mtt-web:$ReleaseTag"
        }
        else {
            $runs.web = Start-AcrBuild 'mtt-web' 'apps/web/Dockerfile.azure' $buildContext @(
                'NEXT_PUBLIC_API_URL=/api', "API_PROXY_TARGET=$apiUrl",
                'NEXT_PUBLIC_AUTH_DISABLED=false'
            )
        }
    }
    if ($deployGpu) {
        $runs.separation = Start-AcrBuild 'mtt-worker-separation' 'services/orchestrator/Dockerfile.separation-gpu' $buildContext
        $runs.muscriptor_bridge = Start-AcrBuild 'mtt-worker-muscriptor-bridge' 'services/orchestrator/Dockerfile.muscriptor-bridge-gpu' $buildContext
    }
    Wait-AcrBuilds $runs

    $rollbacks = @{}
    try {
        if ($deployApi) {
            Write-Step 'Deploying API and running database migrations'
            if (-not $GoogleClientId) {
                $GoogleClientId = (Invoke-AzCli @(
                    'webapp', 'config', 'appsettings', 'list', '-g', $ResourceGroup,
                    '-n', $ApiAppName, '--query', "[?name=='MTT_GOOGLE_CLIENT_ID'].value | [0]",
                    '-o', 'tsv'
                )).Output.Trim()
            }
            if (-not $GoogleClientId) {
                throw 'Google sign-in requires -GoogleClientId or MTT_GOOGLE_CLIENT_ID.'
            }
            Invoke-AzCli @(
                'webapp', 'config', 'appsettings', 'set', '-g', $ResourceGroup,
                '-n', $ApiAppName, '--settings', 'MTT_ENVIRONMENT=production',
                'MTT_AUTH_DISABLED=false', 'MTT_JWT_EXPIRE_MINUTES=1440',
                "MTT_GOOGLE_CLIENT_ID=$GoogleClientId", '-o', 'none'
            ) | Out-Null
            $rollbacks.api = Get-WebAppImage $ApiAppName
            Set-WebAppImage $ApiAppName "$acrServer/mtt-api:$ReleaseTag"
            Wait-Http "$apiUrl/healthz"
            Wait-Http "$apiUrl/openapi.json"
        }
        if ($deployWeb) {
            Write-Step 'Deploying web application'
            $rollbacks.web = Get-WebAppImage $WebAppName
            Set-WebAppImage $WebAppName "$acrServer/mtt-web:$ReleaseTag"
            Wait-Http $webUrl
        }
    }
    catch {
        Write-Warning 'App Service deployment failed; restoring previous image references.'
        if ($rollbacks.api) { Set-WebAppImage $ApiAppName $rollbacks.api }
        if ($rollbacks.web) { Set-WebAppImage $WebAppName $rollbacks.web }
        throw
    }

    if ($deployGpu) {
        Deploy-GpuRuntime
    }

    Save-DeploymentState $hashes $previous $deployApi $deployWeb $deployGpu
    Write-Host "Deployment $ReleaseTag completed." -ForegroundColor Green
}
finally {
    if ($buildContext) { Remove-CleanBuildContext $buildContext }
    Pop-Location
}
