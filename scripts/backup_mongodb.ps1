$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($env:MONGODB_URI)) {
    throw 'Set MONGODB_URI before running this backup.'
}

$mongodump = Get-Command mongodump -ErrorAction SilentlyContinue
if (-not $mongodump) {
    throw 'mongodump was not found. Install the MongoDB Database Tools first.'
}

$backupDirectory = Join-Path (Get-Location) 'backups'
New-Item -ItemType Directory -Path $backupDirectory -Force | Out-Null
$timestamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$archive = Join-Path $backupDirectory "peernet-$timestamp.archive.gz"

& $mongodump.Source --uri $env:MONGODB_URI --archive=$archive --gzip
if ($LASTEXITCODE -ne 0) {
    throw "mongodump failed with exit code $LASTEXITCODE"
}

Write-Output "Database backup created: $archive"

# The papers, the signing key and the checkpoints are files, not database records.
$dataDirectory = if ($env:DATA_DIR) { $env:DATA_DIR } else { Join-Path (Get-Location) 'data' }
if (Test-Path $dataDirectory) {
    $files = Join-Path $backupDirectory "peernet-$timestamp.files.zip"
    Compress-Archive -Path (Join-Path $dataDirectory '*') -DestinationPath $files
    Write-Output "File backup created: $files"
    Write-Output 'It holds the signing key. Keep it encrypted and away from this server.'
} else {
    Write-Warning "No data folder at $dataDirectory. With Docker, back up the volume peernet_data as well."
}
