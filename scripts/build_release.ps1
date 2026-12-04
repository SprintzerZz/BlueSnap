<#
.SYNOPSIS
    Build BlueSnap Windows x64 release artifacts (portable .zip + Inno Setup installer + SHA256SUMS).
.EXAMPLE
    .\scripts\build_release.ps1 -Version 0.1.0
#>

param(
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$Python = if (Test-Path ".venv\Scripts\python.exe") { (Resolve-Path ".venv\Scripts\python.exe").Path } else { "python" }

if (-not $Version) {
    $Version = (& $Python -c "import bluesnap; print(bluesnap.__version__)").Trim()
}
$Version = $Version.TrimStart("v")
Write-Host "==> Building BlueSnap v$Version" -ForegroundColor Cyan

# 1. Ensure icon exists
if (-not (Test-Path "assets\bluesnap.ico")) {
    Write-Host "==> Generating assets\bluesnap.ico"
    & $Python scripts\generate_icon.py
}

# 2. Clean previous build artifacts
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "build", "dist", "release"
New-Item -ItemType Directory -Force "release" | Out-Null

# 3. Build trimmed PyInstaller onedir bundle
Write-Host "==> Running PyInstaller" -ForegroundColor Cyan
& $Python -m PyInstaller packaging\bluesnap.spec --noconfirm --clean

$ExePath = Join-Path $RepoRoot "dist\BlueSnap\BlueSnap.exe"
if (-not (Test-Path $ExePath)) {
    throw "Expected executable not found at $ExePath"
}

# 4. Smoke-test frozen executable (imports WinRT + PySide6 + vendors + i18n)
Write-Host "==> Smoke-testing frozen BlueSnap.exe" -ForegroundColor Cyan
$proc = Start-Process -FilePath $ExePath -ArgumentList "--self-test" -NoNewWindow -PassThru -Wait
if ($proc.ExitCode -ne 0) {
    throw "BlueSnap.exe --self-test failed with exit code $($proc.ExitCode)"
}
Write-Host "    self-test passed (exit code 0)" -ForegroundColor Green

# 5. Create portable ZIP archive
$ZipName = "BlueSnap-v$Version-win64-portable.zip"
$ZipPath = Join-Path $RepoRoot "release\$ZipName"
Write-Host "==> Packaging $ZipName" -ForegroundColor Cyan
Compress-Archive -Path "dist\BlueSnap" -DestinationPath $ZipPath -CompressionLevel Optimal

# 6. Build Inno Setup installer if ISCC is available
$IsccPath = $null
$IsccCmd = Get-Command "iscc.exe" -ErrorAction SilentlyContinue
if ($IsccCmd) {
    $IsccPath = $IsccCmd.Source
} elseif (Test-Path "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") {
    $IsccPath = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
}
if ($IsccPath) {
    Write-Host "==> Building Inno Setup installer via $IsccPath" -ForegroundColor Cyan
    & $IsccPath "/DAppVersion=$Version" "packaging\bluesnap.iss"
    if ($LASTEXITCODE -ne 0) {
        throw "ISCC failed with exit code $LASTEXITCODE"
    }
} else {
    Write-Warning "Inno Setup (ISCC.exe) not found locally; skipping Setup.exe (GitHub Actions will build it automatically)."
}

# 7. Generate SHA256SUMS.txt
Write-Host "==> Generating SHA256SUMS.txt" -ForegroundColor Cyan
$HashLines = Get-ChildItem "release\*" -Include "*.zip", "*.exe" | Sort-Object Name | ForEach-Object {
    $h = (Get-FileHash -Algorithm SHA256 -Path $_.FullName).Hash.ToLowerInvariant()
    "$h  $($_.Name)"
}
Set-Content -Path "release\SHA256SUMS.txt" -Value $HashLines -Encoding UTF8

Write-Host "`n==> Release artifacts ready in release\:" -ForegroundColor Green
Get-ChildItem "release" | Format-Table Name, @{N="SizeMB"; E={[math]::Round($_.Length / 1MB, 2)}} -AutoSize
