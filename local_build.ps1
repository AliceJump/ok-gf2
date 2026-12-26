param(
    [string]$Version = '2.0.0.8',
    [switch]$SkipShortcut
)

$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$buildPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $buildPython)) {
    throw 'Create the Python 3.12 .venv and install requirements.txt before building.'
}
Push-Location -LiteralPath $projectRoot
try {
    $buildArgs = @('-X', 'utf8', 'scripts/build_package.py', '--version', $Version)
    if ($SkipShortcut) { $buildArgs += '--skip-shortcut' }
    & $buildPython @buildArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Package build failed with exit code $LASTEXITCODE"
    }
}
finally {
    Pop-Location
}
