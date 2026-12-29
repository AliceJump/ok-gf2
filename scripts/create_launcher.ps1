<#
.SYNOPSIS
Create the fork-root shortcut to a complete offline package under dist.
.EXAMPLE
.\scripts\create_launcher.ps1 -PackageDirectory 'dist\ok-gf2-fork-1.2.72.2-win-x64'
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$PackageDirectory
)

$ErrorActionPreference = 'Stop'
$forkRoot = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).ProviderPath
$distRoot = (Resolve-Path -LiteralPath (Join-Path $forkRoot 'dist')).ProviderPath
$distPrefix = $distRoot.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar

function Resolve-PackagePath {
    param([string]$Path, [bool]$Directory)

    $resolved = (Resolve-Path -LiteralPath $Path).ProviderPath
    if (-not $resolved.StartsWith($distPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Package paths must remain inside the fork's dist directory: $Path"
    }
    $item = Get-Item -LiteralPath $resolved -Force
    if ($item.PSIsContainer -ne $Directory) {
        throw "Package path has the wrong file type: $Path"
    }
    # Resolve-Path alone does not resolve Windows junctions. Reject links in
    # dist and its descendants so they cannot redirect package files outside it.
    $inspectPath = $resolved
    while ($true) {
        $inspectItem = Get-Item -LiteralPath $inspectPath -Force
        if (($inspectItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Package paths must not traverse junctions or symbolic links: $inspectPath"
        }
        if ($inspectPath.Equals($distRoot, [StringComparison]::OrdinalIgnoreCase)) {
            break
        }
        $inspectPath = [IO.Path]::GetDirectoryName($inspectPath)
    }
    return $resolved
}

if (-not [IO.Path]::IsPathRooted($PackageDirectory)) {
    $PackageDirectory = Join-Path $forkRoot $PackageDirectory
}
$packageRoot = Resolve-PackagePath -Path $PackageDirectory -Directory $true
$launcherPath = Resolve-PackagePath -Path (Join-Path $packageRoot 'ok-gf2.exe') -Directory $false
$null = Resolve-PackagePath -Path (Join-Path $packageRoot 'app\main.py') -Directory $false
$null = Resolve-PackagePath -Path (Join-Path $packageRoot 'runtime\python.exe') -Directory $false
$manifestPath = Resolve-PackagePath -Path (Join-Path $packageRoot 'build-info.json') -Directory $false
$manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$description = 'ok-gf2 Fork offline package'
if ($manifest.version) {
    $description += ' v' + [string]$manifest.version
}

$shortcutPath = Join-Path $forkRoot 'ok-gf2.lnk'
if (Test-Path -LiteralPath $shortcutPath) {
    $existing = Get-Item -LiteralPath $shortcutPath -Force
    if ($existing.PSIsContainer -or (($existing.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)) {
        throw "The shortcut destination must be a regular file: $shortcutPath"
    }
}

# Save and verify a temporary shortcut before replacing the existing entry.
# File.Replace preserves the previous shortcut if replacement fails.
$temporaryPath = Join-Path $forkRoot ('ok-gf2.' + [guid]::NewGuid().ToString('N') + '.tmp.lnk')
$shell = $null
$shortcut = $null
$verified = $null
try {
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($temporaryPath)
    $shortcut.TargetPath = $launcherPath
    $shortcut.WorkingDirectory = $packageRoot
    $shortcut.IconLocation = $launcherPath + ',0'
    $shortcut.Description = $description
    $shortcut.Save()

    $verified = $shell.CreateShortcut($temporaryPath)
    if ($verified.TargetPath -ne $launcherPath -or
        $verified.WorkingDirectory -ne $packageRoot -or
        $verified.IconLocation -ne ($launcherPath + ',0')) {
        throw 'Saved shortcut properties did not match the selected package.'
    }
    if ([IO.File]::Exists($shortcutPath)) {
        [IO.File]::Replace($temporaryPath, $shortcutPath, [NullString]::Value)
    } else {
        [IO.File]::Move($temporaryPath, $shortcutPath)
    }
    Write-Output "Created shortcut: $shortcutPath"
    Write-Output "Package: $packageRoot"
} finally {
    foreach ($comObject in @($verified, $shortcut, $shell)) {
        if ($null -ne $comObject) {
            [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($comObject)
        }
    }
    if ([IO.File]::Exists($temporaryPath)) {
        [IO.File]::Delete($temporaryPath)
    }
}
