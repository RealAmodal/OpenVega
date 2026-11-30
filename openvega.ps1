param(
    [switch]$SetupOnly,
    [switch]$Recovery
)

$ErrorActionPreference = "Stop"
$Runtime = $PSScriptRoot
$Root = Split-Path -Parent $Runtime
$RuntimeRoot = Join-Path $Runtime ".runtime"
$PythonRoot = Join-Path $RuntimeRoot "python"
$Python = Join-Path $PythonRoot "python.exe"
$Version = "3.12.10"
$Url = "https://www.python.org/ftp/python/$Version/python-$Version-embed-amd64.zip"
$ExpectedHash = "4ACBED6DD1C744B0376E3B1CF57CE906F9DC9E95E68824584C8099A63025A3C3"

Set-Location $Runtime

if (Test-Path (Join-Path $Runtime "checksums.txt")) {
    foreach ($Line in Get-Content (Join-Path $Runtime "checksums.txt")) {
        if ($Line -notmatch '^([0-9a-fA-F]{64})  (.+)$') {
            Write-Host "Invalid internal checksum entry." -ForegroundColor Red
            exit 11
        }
        $Expected = $Matches[1].ToLowerInvariant()
        $Relative = $Matches[2].Replace('/', [IO.Path]::DirectorySeparatorChar)
        $Path = Join-Path $Root $Relative
        if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
            Write-Host "Missing OpenVega file: $Relative" -ForegroundColor Red
            exit 12
        }
        $Actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($Actual -ne $Expected) {
            Write-Host "OpenVega file failed verification: $Relative" -ForegroundColor Red
            exit 13
        }
    }
}

function Test-OpenVegaPython {
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { return $false }
    try {
        & $Python -c "import sys, encodings, openvega; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)" *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

if (-not (Test-OpenVegaPython)) {
    $Answer = Read-Host "Download portable Python from python.org? [Y/N]"
    if ($Answer -notmatch '^\s*(y|yes)\s*$') {
        Write-Host "No changes made."
        exit 2
    }

    if ($env:PROCESSOR_ARCHITECTURE -ne "AMD64" -and $env:PROCESSOR_ARCHITEW6432 -ne "AMD64") {
        Write-Host "OpenVega currently supports x64 Windows only." -ForegroundColor Red
        exit 2
    }

    New-Item -ItemType Directory -Path $RuntimeRoot -Force | Out-Null
    $Archive = Join-Path ([IO.Path]::GetTempPath()) "openvega-python-$Version.zip"
    $Staging = Join-Path $RuntimeRoot ("python.new." + $PID)
    try {
        Write-Host "Setting up Python..." -ForegroundColor Yellow
        $ProgressPreference = "SilentlyContinue"
        Invoke-WebRequest -Uri $Url -OutFile $Archive -UseBasicParsing
        $ActualHash = (Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash.ToUpperInvariant()
        if ($ActualHash -ne $ExpectedHash) {
            throw "python.org download did not match the expected SHA-256"
        }
        if (Test-Path $Staging) { Remove-Item $Staging -Recurse -Force }
        New-Item -ItemType Directory -Path $Staging | Out-Null
        Expand-Archive -LiteralPath $Archive -DestinationPath $Staging -Force
        @("python312.zip", ".", "../../..") |
            Set-Content -LiteralPath (Join-Path $Staging "python312._pth") -Encoding Ascii
        if (Test-Path $PythonRoot) { Remove-Item $PythonRoot -Recurse -Force }
        Move-Item -LiteralPath $Staging -Destination $PythonRoot
    } catch {
        Write-Host "Python setup failed: $($_.Exception.Message)" -ForegroundColor Red
        exit 2
    } finally {
        Remove-Item -LiteralPath $Archive -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $Staging -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (-not (Test-OpenVegaPython)) {
        Write-Host "The downloaded Python runtime could not start OpenVega." -ForegroundColor Red
        exit 2
    }
}

if ($SetupOnly) { exit 0 }

if ($Recovery) {
    & $Python -m openvega.recovery
} else {
    & $Python -m openvega
}
exit $LASTEXITCODE
