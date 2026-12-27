[CmdletBinding()]
param(
    [string]$ApiBaseUrl = 'https://app-mtt-api-65tlvuvp.azurewebsites.net/v1',
    [ValidateSet('Both', 'Separation', 'Transcription')]
    [string]$Engine = 'Both',
    [ValidateRange(2, 30)]
    [int]$AudioSeconds = 12,
    [ValidateRange(5, 60)]
    [int]$TimeoutMinutes = 30
)

$ErrorActionPreference = 'Stop'
$projectId = $null

function Invoke-ApiJson {
    param(
        [ValidateSet('GET', 'POST', 'DELETE')]
        [string]$Method,
        [string]$Path,
        [object]$Body
    )
    $request = @{
        Method = $Method
        Uri = "$ApiBaseUrl$Path"
        TimeoutSec = 120
        UseBasicParsing = $true
    }
    if ($null -ne $Body) {
        $request.ContentType = 'application/json'
        $request.Body = $Body | ConvertTo-Json -Depth 8 -Compress
    }
    $response = Invoke-WebRequest @request
    if ([string]::IsNullOrWhiteSpace($response.Content)) { return $null }
    return $response.Content | ConvertFrom-Json
}

function New-TestWavBytes {
    param([int]$Seconds)
    $sampleRate = 44100
    $channels = 2
    $bitsPerSample = 16
    $sampleCount = $sampleRate * $Seconds
    $blockAlign = $channels * ($bitsPerSample / 8)
    $dataLength = $sampleCount * $blockAlign
    $stream = [IO.MemoryStream]::new(44 + $dataLength)
    $writer = [IO.BinaryWriter]::new($stream, [Text.Encoding]::ASCII, $true)
    try {
        $writer.Write([Text.Encoding]::ASCII.GetBytes('RIFF'))
        $writer.Write([uint32](36 + $dataLength))
        $writer.Write([Text.Encoding]::ASCII.GetBytes('WAVE'))
        $writer.Write([Text.Encoding]::ASCII.GetBytes('fmt '))
        $writer.Write([uint32]16)
        $writer.Write([uint16]1)
        $writer.Write([uint16]$channels)
        $writer.Write([uint32]$sampleRate)
        $writer.Write([uint32]($sampleRate * $blockAlign))
        $writer.Write([uint16]$blockAlign)
        $writer.Write([uint16]$bitsPerSample)
        $writer.Write([Text.Encoding]::ASCII.GetBytes('data'))
        $writer.Write([uint32]$dataLength)
        $frequencies = @(261.63, 329.63, 392.0, 523.25, 493.88, 392.0, 329.63, 293.66)
        $noteDuration = 0.6
        for ($index = 0; $index -lt $sampleCount; $index++) {
            $time = $index / $sampleRate
            $noteIndex = [int][Math]::Floor($time / $noteDuration) % $frequencies.Count
            $noteTime = $time % $noteDuration
            $frequency = $frequencies[$noteIndex]
            $attack = [Math]::Min(1.0, $noteTime / 0.008)
            $decay = [Math]::Exp(-2.4 * $noteTime / $noteDuration)
            $release = [Math]::Min(1.0, ($noteDuration - $noteTime) / 0.04)
            $envelope = $attack * $decay * $release
            $phase = 2 * [Math]::PI * $frequency * $noteTime
            $signal = $envelope * (
                0.42 * [Math]::Sin($phase) +
                0.20 * [Math]::Sin(2 * $phase + 0.15) +
                0.11 * [Math]::Sin(3 * $phase + 0.32) +
                0.06 * [Math]::Sin(4 * $phase + 0.47)
            )
            $sample = [int16][Math]::Round(32767 * $signal)
            $writer.Write($sample)
            $writer.Write($sample)
        }
        $writer.Flush()
        return ,$stream.ToArray()
    }
    finally {
        $writer.Dispose()
        $stream.Dispose()
    }
}

function Wait-Job {
    param([string]$JobId, [string]$Label)
    $deadline = [DateTimeOffset]::UtcNow.AddMinutes($TimeoutMinutes)
    $lastSnapshot = ''
    while ([DateTimeOffset]::UtcNow -lt $deadline) {
        $job = Invoke-ApiJson -Method GET -Path "/jobs/$JobId"
        $snapshot = "$($job.state)|$($job.stage)|$($job.progress)|$($job.detail)"
        if ($snapshot -ne $lastSnapshot) {
            Write-Host "${Label}: state=$($job.state) stage=$($job.stage) progress=$($job.progress)% detail=$($job.detail)"
            $lastSnapshot = $snapshot
        }
        if ($job.state -eq 'completed') { return $job }
        if ($job.state -in @('failed', 'cancelled')) {
            throw "$Label terminó en estado $($job.state): $($job.error ?? $job.detail)"
        }
        Start-Sleep -Seconds 5
    }
    throw "$Label superó el tiempo máximo de $TimeoutMinutes minutos"
}

try {
    $startedAt = [DateTimeOffset]::UtcNow
    $project = Invoke-ApiJson -Method POST -Path '/projects' -Body @{
        title = "GCP deployment smoke $($startedAt.ToString('yyyyMMdd-HHmmss'))"
        rights_confirmed = $true
        analytics_consent = $false
        training_consent = $false
    }
    $projectId = $project.id
    Write-Host "Proyecto temporal creado: $projectId"

    $wav = New-TestWavBytes -Seconds $AudioSeconds
    $upload = Invoke-ApiJson -Method POST -Path "/projects/$projectId/uploads" -Body @{
        filename = 'deployment-smoke.wav'
        content_type = 'audio/wav'
        size_bytes = $wav.Length
    }
    $uploadHeaders = @{}
    foreach ($property in $upload.headers.PSObject.Properties) {
        $uploadHeaders[$property.Name] = [string]$property.Value
    }
    Invoke-WebRequest `
        -Method PUT `
        -Uri $upload.upload_url `
        -Headers $uploadHeaders `
        -Body $wav `
        -TimeoutSec 120 `
        -UseBasicParsing | Out-Null
    $asset = Invoke-ApiJson `
        -Method POST `
        -Path "/projects/$projectId/uploads/$($upload.asset_id)/complete"
    Write-Host "Audio sintético validado: asset $($asset.id)"

    $separationResult = $null
    if ($Engine -in @('Both', 'Separation')) {
        $separation = Invoke-ApiJson -Method POST -Path "/projects/$projectId/separations" -Body @{
            audio_asset_id = $upload.asset_id
            separation_profile = 'quality'
            allow_fallback = $false
            separation_options = @{ overlap = 0.25 }
        }
        $separationResult = Wait-Job -JobId $separation.job_id -Label 'Separation'
        $assets = @(Invoke-ApiJson -Method GET -Path "/projects/$projectId/assets")
        $actualStems = @(
            $assets |
                Where-Object kind -EQ 'stem' |
                ForEach-Object { $_.stem_name }
        )
        $missingStems = @(
            @('vocals', 'piano', 'bass', 'drums', 'guitar', 'other') |
                Where-Object { $_ -notin $actualStems }
        )
        if ($missingStems.Count) {
            throw "La separación no publicó los stems esperados: $($missingStems -join ', ')"
        }
        Write-Host "Separation: seis stems publicados"
    }

    $transcriptionResult = $null
    if ($Engine -in @('Both', 'Transcription')) {
        $transcription = Invoke-ApiJson -Method POST -Path "/projects/$projectId/transcriptions" -Body @{
            audio_asset_id = $upload.asset_id
            mode = 'literal'
            transcription_engine = 'muscriptor'
            instruments = @()
            allow_fallback = $false
            separation_options = @{ overlap = 0.25 }
            notation = @{ quantization = 'adaptive'; preserve_microtiming = $false }
        }
        $transcriptionResult = Wait-Job -JobId $transcription.job_id -Label 'Transcription'
        $tracks = @(Invoke-ApiJson -Method GET -Path "/projects/$projectId/tracks")
        $eventCount = 0
        foreach ($track in $tracks) {
            foreach ($version in @($track.versions)) {
                $eventCount += [int]$version.n_events
            }
        }
        if ($eventCount -lt 1) {
            throw 'La transcripción terminó sin publicar eventos MIDI'
        }
        Write-Host "Transcription (MuScriptor medium): $eventCount eventos MIDI publicados"
    }

    $elapsed = [DateTimeOffset]::UtcNow - $startedAt
    $separationJobId = if ($null -ne $separationResult) {
        $separationResult.job_id
    } else {
        $null
    }
    $transcriptionJobId = if ($null -ne $transcriptionResult) {
        $transcriptionResult.job_id
    } else {
        $null
    }
    [pscustomobject]@{
        status = 'ok'
        separation_job = $separationJobId
        transcription_job = $transcriptionJobId
        elapsed_seconds = [Math]::Round($elapsed.TotalSeconds, 1)
    } | ConvertTo-Json -Compress | Write-Host
}
finally {
    if ($projectId) {
        try {
            Invoke-ApiJson -Method DELETE -Path "/projects/$projectId" | Out-Null
            Write-Host "Proyecto temporal eliminado: $projectId"
        }
        catch {
            Write-Warning "No se pudo eliminar el proyecto temporal ${projectId}: $($_.Exception.Message)"
        }
    }
}
