$ErrorActionPreference = 'Stop'

$projectRoot = $PSScriptRoot
Set-Location -LiteralPath $projectRoot

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw 'Python is not on PATH.'
}
if (-not (Test-Path -LiteralPath 'rom/Marica - Shinjitsu no Sekai (Japan).cue' -PathType Leaf)) {
    throw 'Original disc CUE is missing from rom/.'
}
foreach ($name in @('Track 1', 'Track 2')) {
    $source = "rom/Marica - Shinjitsu no Sekai (Japan) ($name).bin"
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
        throw "Original disc track is missing: $source"
    }
}

$output = Join-Path $projectRoot 'work/build/final'
Write-Host "Building complete Chinese disc image in $output"
& python 'tools/build-release.py' '--out-dir' $output
if ($LASTEXITCODE -ne 0) {
    throw "Build failed with exit code $LASTEXITCODE. Check the messages above."
}
foreach ($name in @('Marica-CN.bin', 'Marica-CN.cue', 'SHA256SUMS.txt')) {
    if (-not (Test-Path -LiteralPath (Join-Path $output $name) -PathType Leaf)) {
        throw "Build reported success but output is missing: $name"
    }
}
$temporaryTrack = Join-Path $projectRoot 'work/build/temp/track01-patched.bin'
if (Test-Path -LiteralPath $temporaryTrack -PathType Leaf) {
    Remove-Item -LiteralPath $temporaryTrack -Force
}
Write-Host "Build verified: $(Join-Path $output 'Marica-CN.cue')"
