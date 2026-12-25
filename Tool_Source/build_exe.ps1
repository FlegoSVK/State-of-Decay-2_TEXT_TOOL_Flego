$ErrorActionPreference = "Stop"
$toolSrc  = Split-Path -Parent $MyInvocation.MyCommand.Path
$rootDir  = Split-Path -Parent $toolSrc
$scriptPy = Join-Path $toolSrc "sod2_text_tool.py"
$iconPath = Join-Path $toolSrc "app_icon.ico"
$buildDir = Join-Path $toolSrc "build"
$specDir  = $toolSrc
$exeName  = "State of Decay 2_TEXT_TOOL_Flego"

$pyiArgs = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--onefile",
    "--console",
    "--name", $exeName,
    "--distpath", $rootDir,
    "--workpath", $buildDir,
    "--specpath", $specDir,
    "--exclude-module", "tkinter",
    "--exclude-module", "numpy",
    "--exclude-module", "matplotlib",
    "--exclude-module", "cv2",
    "--exclude-module", "PyQt6",
    "--exclude-module", "PIL",
    "--exclude-module", "vtk",
    "--exclude-module", "customtkinter",
    "--exclude-module", "capstone",
    "--exclude-module", "cryptography",
    "--exclude-module", "Crypto",
    "--exclude-module", "fontTools"
)

if (Test-Path $iconPath) {
    $icoBytes = [System.IO.File]::ReadAllBytes($iconPath)
    if ($icoBytes.Length -ge 4 -and $icoBytes[0] -eq 0 -and $icoBytes[1] -eq 0 -and $icoBytes[2] -eq 1 -and $icoBytes[3] -eq 0) {
        $pyiArgs += @("--icon", $iconPath)
        Write-Host "Using icon: $iconPath ($($icoBytes.Length) B)"
    }
}

$pyiArgs += $scriptPy

Write-Host "Building $exeName.exe into $rootDir ..."
& python @pyiArgs

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

$finalExe = Join-Path $rootDir "$exeName.exe"
Get-Item $finalExe | Select-Object FullName, Length, LastWriteTime | Format-Table -AutoSize
