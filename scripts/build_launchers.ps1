$ErrorActionPreference = "Stop"

$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    throw "Windows C# compiler not found at $csc"
}

$repoRoot = Split-Path -Parent $PSScriptRoot
$assetsDir = Join-Path $repoRoot "src\ecrivez_librement\assets"
$appIcon = Join-Path $assetsDir "app_icon.ico"

$imeOut = Join-Path $repoRoot "EcrivezLibrement.exe"
$imeSrc = Join-Path $repoRoot "launchers\EcrivezLibrementLauncher.cs"

Write-Host "Building $imeOut ..."
& $csc /nologo /optimize+ /target:winexe "/win32icon:$appIcon" "/out:$imeOut" /reference:System.Windows.Forms.dll $imeSrc
if ($LASTEXITCODE -ne 0) { throw "Failed to compile EcrivezLibrement.exe" }

Write-Host "Done:"
Get-Item $imeOut | Select-Object FullName, Length
