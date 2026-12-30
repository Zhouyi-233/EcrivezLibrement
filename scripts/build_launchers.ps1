$ErrorActionPreference = "Stop"

$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    throw "Windows C# compiler not found at $csc"
}

$repoRoot = Split-Path -Parent $PSScriptRoot
$assetsDir = Join-Path $repoRoot "src\ecrivez_librement\assets"
$appIcon = Join-Path $assetsDir "app_icon.ico"
$llamaIcon = Join-Path $assetsDir "llama_toggle_icon.ico"

$imeOut = Join-Path $repoRoot "EcrivezLibrement.exe"
$imeSrc = Join-Path $repoRoot "launchers\EcrivezLibrementLauncher.cs"

Write-Host "Building $imeOut ..."
& $csc /nologo /optimize+ /target:winexe "/win32icon:$appIcon" "/out:$imeOut" /reference:System.Windows.Forms.dll $imeSrc
if ($LASTEXITCODE -ne 0) { throw "Failed to compile EcrivezLibrement.exe" }

$llamaDir = "D:\llama.cpp"
if (Test-Path $llamaDir) {
    $llamaOut = Join-Path $llamaDir "LlamaServerToggle.exe"
} else {
    $llamaOut = Join-Path $repoRoot "LlamaServerToggle.exe"
}
$llamaSrc = Join-Path $repoRoot "launchers\LlamaServerToggle.cs"

Write-Host "Building $llamaOut ..."
& $csc /nologo /optimize+ /target:winexe "/win32icon:$llamaIcon" "/out:$llamaOut" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll $llamaSrc
if ($LASTEXITCODE -ne 0) { throw "Failed to compile LlamaServerToggle.exe" }

Write-Host "Done:"
Get-Item $imeOut, $llamaOut | Select-Object FullName, Length
