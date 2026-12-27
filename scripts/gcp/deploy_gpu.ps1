[CmdletBinding()]
param(
    [ValidateSet('Validate', 'Bootstrap', 'BuildSeparation', 'BuildMuscriptor', 'Build', 'Deploy', 'All')]
    [string]$Mode = 'All',
    [string]$ProjectId = 'musictotab-gpu-jgsl-20260830',
    [string]$Region = 'europe-west4',
    [string]$Repository = 'musictotab',
    [ValidateSet('nvidia-rtx-pro-6000', 'nvidia-l4')]
    [string]$GpuType = 'nvidia-rtx-pro-6000',
    [string]$ReleaseTag = (Get-Date -Format 'yyyyMMdd-HHmmss'),
    [string]$HuggingFaceTokenFile = "$env:USERPROFILE\.cache\huggingface\token",
    [switch]$ProvisionHuggingFaceSecret
)

$ErrorActionPreference = 'Stop'
$Workspace = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Python = Join-Path $Workspace '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { throw "No existe $Python" }
$Arguments = @(
    (Join-Path $PSScriptRoot 'deploy_gpu.py'),
    '--mode', $Mode,
    '--project-id', $ProjectId,
    '--region', $Region,
    '--repository', $Repository,
    '--gpu-type', $GpuType,
    '--release-tag', $ReleaseTag,
    '--hugging-face-token-file', $HuggingFaceTokenFile
)
if ($ProvisionHuggingFaceSecret) { $Arguments += '--provision-hugging-face-secret' }
& $Python @Arguments
if ($LASTEXITCODE -ne 0) { throw "El despliegue Google Cloud terminó con código $LASTEXITCODE" }
