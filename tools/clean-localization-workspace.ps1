$ErrorActionPreference = 'Stop'
# Default is a preview. --apply removes only the explicit regenerable outputs.
$apply = $args -contains '--apply'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$prefix = $root + [IO.Path]::DirectorySeparatorChar
$validated = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
function Resolve-WorkspacePath([string]$relative) {
    $full = [IO.Path]::GetFullPath((Join-Path $root $relative))
    if (-not $full.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Path escapes workspace: $relative"
    }
    $part = $full
    while ($part -ne $root) {
        if ($validated.Contains($part)) { break }
        if ((Test-Path -LiteralPath $part) -and
            ((Get-Item -LiteralPath $part -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Refusing linked path: $part"
        }
        [void]$validated.Add($part)
        $part = Split-Path -Parent $part
    }
    return $full
}
$selection = @(Import-Csv -LiteralPath (Resolve-WorkspacePath 'analysis/localization-images.csv') -Encoding UTF8)
$manifestPath = Resolve-WorkspacePath 'work/imageori/manifests/image-manifest.csv'
$supplemental = @(Import-Csv -LiteralPath (Resolve-WorkspacePath 'work/imageori/manifests/supplemental-image-manifest.csv') -Encoding UTF8)
$keepImages = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
foreach ($row in $selection) {
    foreach ($field in @('Png', 'IndexedPng', 'PaletteCsv')) {
        $path = Resolve-WorkspacePath $row.$field
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing retained asset: $path" }
        [void]$keepImages.Add($path)
    }
}
foreach ($row in $supplemental) {
    $path = Resolve-WorkspacePath $row.indexed
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing supplemental asset: $path" }
    [void]$keepImages.Add($path)
}
# Verify every existing edit still has an original before removing anything.
foreach ($edit in Get-ChildItem -LiteralPath (Resolve-WorkspacePath 'work/imageedit') -File -Recurse -Filter '*.png') {
    $relative = [IO.Path]::GetRelativePath((Resolve-WorkspacePath 'work/imageedit'), $edit.FullName)
    $original = Resolve-WorkspacePath (Join-Path 'work/imageori' $relative)
    if (-not $keepImages.Contains($original)) { throw "Unselected manual edit: $relative" }
}
$targets = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
foreach ($relative in @('work/imageall', 'work/decoded', 'work/images', 'work/text/japan',
    'work/text/catalog/raw-sjis-strings.csv', 'work/translation/噪声归档.txt',
    'work/translation/validation-report.txt', 'work/translation/unit-split-report.txt')) {
    $path = Resolve-WorkspacePath $relative
    if (Test-Path -LiteralPath $path) {
        if (Test-Path -LiteralPath $path -PathType Leaf) { [void]$targets.Add($path) }
        else {
            foreach ($file in Get-ChildItem -LiteralPath $path -File -Recurse -Force) {
                [void]$targets.Add((Resolve-WorkspacePath ([IO.Path]::GetRelativePath($root, $file.FullName))))
            }
        }
    }
}
foreach ($file in Get-ChildItem -LiteralPath (Resolve-WorkspacePath 'work/imageori') -File -Recurse) {
    if ($file.Extension -in @('.png', '.csv') -and
        $file.FullName -notlike '*\manifests\*' -and $file.Name -ne 'sprites-template.csv' -and
        -not $keepImages.Contains($file.FullName)) { [void]$targets.Add($file.FullName) }
}
foreach ($file in Get-ChildItem -LiteralPath (Resolve-WorkspacePath 'work/text/catalog/japan') -File -Filter '*.txt') {
    [void]$targets.Add($file.FullName)
}
# Loose image trials can always be reproduced by the retained analysis scripts.
foreach ($file in Get-ChildItem -LiteralPath (Resolve-WorkspacePath 'temp') -File -Filter '*.png') {
    [void]$targets.Add($file.FullName)
}
$protected = @{}
foreach ($relative in @('work/translation', 'work/imageedit', 'work/fonts', 'tools', 'analysis')) {
    foreach ($file in Get-ChildItem -LiteralPath (Resolve-WorkspacePath $relative) -File -Recurse) {
        if (-not $targets.Contains($file.FullName)) {
            $protected[$file.FullName] = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
        }
    }
}
$bytes = 0L
foreach ($path in $targets) { $bytes += (Get-Item -LiteralPath $path).Length }
Write-Output ("Planned removal: {0} files, {1:N2} MiB; keep {2} normal + {3} supplemental pictures" -f $targets.Count, ($bytes / 1MB), $selection.Count, $supplemental.Count)
if (-not $apply) { Write-Output 'Preview only. Pass --apply to clean.'; exit 0 }
$selection | Select-Object -Property * -ExcludeProperty Purpose | Export-Csv -LiteralPath $manifestPath -Encoding UTF8 -NoTypeInformation
foreach ($path in $targets) {
    $checked = Resolve-WorkspacePath ([IO.Path]::GetRelativePath($root, $path))
    Remove-Item -LiteralPath $checked -Force
}
foreach ($relative in @('work/imageall', 'work/decoded', 'work/images', 'work/text/japan', 'work/imageori')) {
    $path = Resolve-WorkspacePath $relative
    if (Test-Path -LiteralPath $path -PathType Container) {
        $directories = @(Get-ChildItem -LiteralPath $path -Directory -Recurse | Sort-Object { $_.FullName.Length } -Descending)
        foreach ($dir in $directories) {
            if (@(Get-ChildItem -LiteralPath $dir.FullName -Force).Count -eq 0) {
                Remove-Item -LiteralPath (Resolve-WorkspacePath ([IO.Path]::GetRelativePath($root, $dir.FullName))) -Force
            }
        }
        if (@(Get-ChildItem -LiteralPath $path -Force).Count -eq 0) { Remove-Item -LiteralPath $path -Force }
    }
}
foreach ($path in $protected.Keys) {
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $protected[$path]) { throw "Protected file changed: $path" }
}
[ordered]@{ removed_files=$targets.Count; removed_bytes=$bytes; normal_images=$selection.Count;
    supplemental_images=$supplemental.Count; protected_files_verified=$protected.Count } |
    ConvertTo-Json | Set-Content -LiteralPath (Resolve-WorkspacePath 'work/extracted/workspace-cleanup.json') -Encoding UTF8
Write-Output "Cleanup complete; $($protected.Count) protected files unchanged."
exit 0
