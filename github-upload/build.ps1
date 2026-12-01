$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = if ($env:POMELO_PYTHON) { $env:POMELO_PYTHON } else { 'python' }
$BuildRoot = Join-Path $ProjectRoot 'build'
$DistRoot = Join-Path $ProjectRoot 'dist'
$WorkRoot = Join-Path $BuildRoot 'work'
$ReleaseRoot = Join-Path $DistRoot 'POMELO-v1.1.0-beta.1'
$Version = '1.1.0-beta.1'
$PreviousVersion = '1.0.0'
$ArchivePath = Join-Path $DistRoot "POMELO-v$Version-win64-portable.zip"

function Invoke-Checked([string]$File, [string[]]$Arguments) {
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed ($LASTEXITCODE): $File $($Arguments -join ' ')"
    }
}

Set-Location $ProjectRoot
if (-not (Get-Command $Python -ErrorAction SilentlyContinue)) {
    throw "Python was not found: $Python"
}

$dependencyArgs = @('-c', 'import PyInstaller, PySide6, openai, dotenv, yt_dlp, yt_dlp_ejs; print(1)')
Invoke-Checked $Python $dependencyArgs
$syntaxArgs = @('-m', 'py_compile', 'app_paths.py', 'api_config.py', 'cookie_manager.py', 'worker.py', 'gui.py', 'youtube-subtitle-tool.py', 'translator.py', 'asr.py', 'asr_pipeline.py', 'test_gui.py', 'test_translator.py')
Invoke-Checked $Python $syntaxArgs

$oldQtPlatform = $env:QT_QPA_PLATFORM
$env:QT_QPA_PLATFORM = 'offscreen'
try {
    $testArgs = @('-m', 'unittest', 'test_gui.py', 'test_translator.py')
    Invoke-Checked $Python $testArgs
} finally {
    if ($null -eq $oldQtPlatform) { Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue }
    else { $env:QT_QPA_PLATFORM = $oldQtPlatform }
}

if (Test-Path -LiteralPath $BuildRoot) {
    Remove-Item -LiteralPath $BuildRoot -Recurse -Force
}
if (Test-Path -LiteralPath $ReleaseRoot) {
    Remove-Item -LiteralPath $ReleaseRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $DistRoot -Force | Out-Null

$buildArgs = @('-m', 'PyInstaller', '--noconfirm', '--clean', '--distpath', $DistRoot, '--workpath', $WorkRoot, (Join-Path $ProjectRoot 'pomelo.spec'))
Invoke-Checked $Python $buildArgs

$PyInstallerRoot = Join-Path $DistRoot 'POMELO'
if (Test-Path -LiteralPath $PyInstallerRoot) {
    Move-Item -LiteralPath $PyInstallerRoot -Destination $ReleaseRoot -Force
}

if (-not (Test-Path -LiteralPath (Join-Path $ReleaseRoot 'POMELO.exe'))) {
    throw 'Build result is missing POMELO.exe'
}
if (-not (Test-Path -LiteralPath (Join-Path $ReleaseRoot 'pomelo-worker.exe'))) {
    throw 'Build result is missing pomelo-worker.exe'
}

Copy-Item -LiteralPath (Join-Path $ProjectRoot 'README.md') -Destination $ReleaseRoot -Force
Copy-Item -LiteralPath (Join-Path $ProjectRoot 'THIRD_PARTY_NOTICES.txt') -Destination $ReleaseRoot -Force

$dependencyRecord = Join-Path $ReleaseRoot 'BUILD_DEPENDENCIES.txt'
& $Python -m pip freeze | Out-File -LiteralPath $dependencyRecord -Encoding utf8
if ($LASTEXITCODE -ne 0) {
    throw 'Unable to record build dependency versions'
}

$deno = Get-Command deno -ErrorAction SilentlyContinue
if ($null -ne $deno) {
    $runtimeRoot = Join-Path $ReleaseRoot 'runtime'
    New-Item -ItemType Directory -Path $runtimeRoot -Force | Out-Null
    Copy-Item -LiteralPath $deno.Source -Destination (Join-Path $runtimeRoot 'deno.exe') -Force
    Write-Host "Bundled Deno: $($deno.Source)"
} else {
    Write-Warning 'Deno was not found; the release requires a system Deno for JS challenge tasks.'
}

$sensitiveNames = @('.env', 'cookies.txt', 'translation_cache', 'subtitles', '*.srt', '*.vtt', '*.json3')
$leaks = Get-ChildItem -LiteralPath $ReleaseRoot -Recurse -Force -File | Where-Object {
    $name = $_.Name
    $sensitiveNames | Where-Object { $name -like $_ } | Select-Object -First 1
}
if ($leaks) {
    throw "Release directory contains sensitive files: $($leaks.FullName -join ', ')"
}

if (Test-Path -LiteralPath $ArchivePath) {
    Remove-Item -LiteralPath $ArchivePath -Force
}
Compress-Archive -Path (Join-Path $ReleaseRoot '*') -DestinationPath $ArchivePath -CompressionLevel Optimal
if (-not (Test-Path -LiteralPath $ArchivePath)) {
    throw 'Portable release archive was not created'
}

Write-Host "POMELO v$Version build completed: $ReleaseRoot"
Write-Host "Portable archive: $ArchivePath"



