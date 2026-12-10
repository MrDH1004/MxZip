# Copies a published GitHub release's installer and SHA-256 file into the OneDrive AppPatch folder
# (OneDrive - <company>\AppPatch\MxZip), next to the other apps' builds. Run after the release CI has finished.
#   powershell -ExecutionPolicy Bypass -File publish_apppatch.ps1 [-Version 1.0.14]
param([string]$Version = "")
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
if (-not $Version) {
    $Version = (Select-String -Path "$root\version.py" -Pattern '__version__ = "([^"]+)"').Matches[0].Groups[1].Value
}
$oneDrive = $env:OneDriveCommercial
if (-not $oneDrive -or -not (Test-Path "$oneDrive\AppPatch")) {
    $oneDrive = Get-ChildItem $env:USERPROFILE -Directory -Filter "OneDrive - *" |
        Where-Object { Test-Path (Join-Path $_.FullName "AppPatch") } | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $oneDrive) { throw "OneDrive AppPatch folder not found" }
$target = Join-Path $oneDrive "AppPatch\MxZip"
New-Item -ItemType Directory -Force $target | Out-Null

$stage = Join-Path ([IO.Path]::GetTempPath()) "mxzip-apppatch-$Version"
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory $stage | Out-Null
$exe = "MxZip-setup-$Version.exe"
gh release download "v$Version" -R MrDH1004/MxZip -D $stage -p $exe -p "$exe.sha256"
if ($LASTEXITCODE) { throw "gh release download v$Version failed" }

# the .sha256 holds "<hash>  <name>": check the download before it is shared
$expected = ((Get-Content "$stage\$exe.sha256" -Raw).Trim() -split '\s+')[0].ToLower()
$actual = (Get-FileHash "$stage\$exe" -Algorithm SHA256).Hash.ToLower()
if ($expected -ne $actual) { throw "SHA-256 mismatch: $exe" }

Copy-Item "$stage\$exe", "$stage\$exe.sha256" $target -Force
Remove-Item -Recurse -Force $stage
$copied = (Get-FileHash (Join-Path $target $exe) -Algorithm SHA256).Hash.ToLower()
if ($copied -ne $expected) { throw "SHA-256 mismatch after copy: $target\$exe" }
Write-Output "AppPatch: $target\$exe ($expected)"
