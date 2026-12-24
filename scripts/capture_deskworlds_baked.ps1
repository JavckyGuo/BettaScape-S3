param(
    [Parameter(Mandatory=$true)][string]$OutputDirectory,
    [ValidateSet(1,2,4)][int]$AtlasScale=2,
    [string]$Python=(Join-Path $PSScriptRoot '..\.fish-tools\Scripts\python.exe'),
    [switch]$KeepChunks
)
$ErrorActionPreference='Stop'
$output=[IO.Path]::GetFullPath($OutputDirectory)
$chunkRoot=$output+'.chunks'
if ((Test-Path -LiteralPath $output) -or (Test-Path -LiteralPath $chunkRoot)) {
    throw 'Output and chunk directories must not already exist.'
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {throw "Python not found: $Python"}
New-Item -ItemType Directory -Path $chunkRoot | Out-Null
$chunks=@()
foreach ($start in @(0,42,84,126)) {
    $end=$start+42
    $chunk=Join-Path $chunkRoot "chunk-$start"
    & node (Join-Path $PSScriptRoot 'render_deskworlds_reference.cjs') --bake --atlas-scale $AtlasScale --start $start --limit $end --out $chunk
    if ($LASTEXITCODE -ne 0) {throw "Capture failed at frame $start. Chunks remain at $chunkRoot"}
    $chunks+=$chunk
}
& $Python -B (Join-Path $PSScriptRoot 'merge_deskworlds_chunks.py') --out $output @chunks
if ($LASTEXITCODE -ne 0) {throw "Merge failed. Chunks remain at $chunkRoot"}
if (-not $KeepChunks) {
    $resolved=(Resolve-Path -LiteralPath $chunkRoot).Path
    $parent=[IO.Path]::GetDirectoryName($output)
    if ([IO.Path]::GetDirectoryName($resolved) -ne $parent -or
        [IO.Path]::GetFileName($resolved) -ne ([IO.Path]::GetFileName($output)+'.chunks')) {
        throw 'Unexpected chunk directory path. Cleanup skipped.'
    }
    Remove-Item -LiteralPath $resolved -Recurse -Force
}
