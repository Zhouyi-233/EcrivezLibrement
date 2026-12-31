param(
    [switch]$SkipZip
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $repoRoot ".venv\Scripts\python.exe"
$python = if (Test-Path $venvPython) { $venvPython } else { "python" }

Write-Host "Using Python: $python"

# Ensure PyInstaller is available without writing pip cache to C:\
& $python -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing PyInstaller (--no-cache-dir)..."
    & $python -m pip install --no-cache-dir "pyinstaller>=6.0.0"
    if ($LASTEXITCODE -ne 0) { throw "Failed to install PyInstaller" }
}

$distDir = Join-Path $repoRoot "dist"
$workDir = Join-Path $repoRoot "build\pyinstaller"
$specPath = Join-Path $repoRoot "scripts\ecrivez_librement.spec"

Write-Host "Building portable Windows bundle..."
& $python -m PyInstaller --noconfirm --clean --distpath $distDir --workpath $workDir $specPath
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

$bundleDir = Join-Path $distDir "EcrivezLibrement"
$outExe = Join-Path $bundleDir "EcrivezLibrement.exe"
if (-not (Test-Path $outExe)) {
    throw "Expected executable not found: $outExe"
}

Copy-Item (Join-Path $repoRoot "LICENSE") -Destination $bundleDir -Force
Copy-Item (Join-Path $repoRoot "README.md") -Destination $bundleDir -Force
Copy-Item (Join-Path $repoRoot "README_EN.md") -Destination $bundleDir -Force

if (-not $SkipZip) {
    $zipPath = Join-Path $distDir "EcrivezLibrement-win64-portable.zip"
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
    Write-Host "Creating portable zip: $zipPath"
    Compress-Archive -Path "$bundleDir\*" -DestinationPath $zipPath -CompressionLevel Optimal
    Get-Item $zipPath | Select-Object FullName, @{Name="SizeMB";Expression={[math]::Round($_.Length/1MB,2)}}
} else {
    Write-Host "Portable bundle ready at: $bundleDir"
}
