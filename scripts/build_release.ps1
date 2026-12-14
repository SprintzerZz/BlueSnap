<#
.SYNOPSIS
    Build BlueSnap (Rust + Tauri 2) Windows x64 release artifacts:
    portable .zip + Inno Setup installer + SHA256SUMS.txt.
.EXAMPLE
    .\scripts\build_release.ps1 -Version 0.2.0
#>

param(
    [string]$Version = "",
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$CargoToml = Join-Path $RepoRoot "src-tauri\Cargo.toml"
if (-not $Version) {
    $verLine = Select-String -Path $CargoToml -Pattern '^\s*version\s*=\s*"([^"]+)"' | Select-Object -First 1
    if (-not $verLine) {
        throw "Could not parse version from $CargoToml"
    }
    $Version = $verLine.Matches[0].Groups[1].Value
}
$Version = $Version.TrimStart("v")
Write-Host "==> Building BlueSnap v$Version (Rust + Tauri 2)" -ForegroundColor Cyan

# 1. Build Rust release binary
$TauriDir = Join-Path $RepoRoot "src-tauri"
if (-not $SkipBuild) {
    Write-Host "==> Running cargo build --release" -ForegroundColor Cyan
    Push-Location $TauriDir
    try {
        cargo build --release
        if ($LASTEXITCODE -ne 0) {
            throw "cargo build --release failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
}

$ReleaseBinDir = Join-Path $TauriDir "target\release"
$BuiltExe = Join-Path $ReleaseBinDir "bluesnap.exe"
if (-not (Test-Path $BuiltExe)) {
    throw "Expected compiled binary not found at $BuiltExe"
}

# 2. Stage clean dist\BlueSnap\ payload
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "dist\BlueSnap", "release"
New-Item -ItemType Directory -Force "dist\BlueSnap", "release" | Out-Null

$StagedExe = Join-Path $RepoRoot "dist\BlueSnap\BlueSnap.exe"
Copy-Item -Path $BuiltExe -Destination $StagedExe -Force

# GNU toolchain builds require WebView2Loader.dll alongside the binary;
# MSVC builds embed WebView2Loader statically into BlueSnap.exe.
$Wv2Dll = Join-Path $ReleaseBinDir "WebView2Loader.dll"
if (Test-Path $Wv2Dll) {
    Copy-Item -Path $Wv2Dll -Destination (Join-Path $RepoRoot "dist\BlueSnap\WebView2Loader.dll") -Force
}

# 3. Smoke-test staged binary (Win32 PnP battery + Classic Bluetooth enumeration)
Write-Host "==> Smoke-testing staged BlueSnap.exe" -ForegroundColor Cyan
$proc = Start-Process -FilePath $StagedExe -ArgumentList "--self-test" -NoNewWindow -PassThru -Wait
if ($proc.ExitCode -ne 0) {
    throw "BlueSnap.exe --self-test failed with exit code $($proc.ExitCode)"
}
Write-Host "    self-test passed (exit code 0)" -ForegroundColor Green

# 4. Create portable ZIP archive
$ZipName = "BlueSnap-v$Version-win64-portable.zip"
$ZipPath = Join-Path $RepoRoot "release\$ZipName"
Write-Host "==> Packaging $ZipName" -ForegroundColor Cyan
Compress-Archive -Path "dist\BlueSnap" -DestinationPath $ZipPath -CompressionLevel Optimal

# 5. Build Inno Setup installer if ISCC is available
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

# 6. Generate SHA256SUMS.txt
Write-Host "==> Generating SHA256SUMS.txt" -ForegroundColor Cyan
$HashLines = Get-ChildItem "release\*" -Include "*.zip", "*.exe" | Sort-Object Name | ForEach-Object {
    $h = (Get-FileHash -Algorithm SHA256 -Path $_.FullName).Hash.ToLowerInvariant()
    "$h  $($_.Name)"
}
Set-Content -Path "release\SHA256SUMS.txt" -Value $HashLines -Encoding UTF8

Write-Host "`n==> Release artifacts ready in release\:" -ForegroundColor Green
Get-ChildItem "release" | Format-Table Name, @{N="SizeMB"; E={[math]::Round($_.Length / 1MB, 2)}} -AutoSize
