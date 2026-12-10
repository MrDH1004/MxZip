# MxZip 빌드: 버전 리소스 → 셸 확장 DLL → PyInstaller exe → 설치 파일(Inno Setup) → SHA-256.
#   -Stage app        DLL과 exe까지 (CI는 이 결과를 SignPath로 서명한 뒤 installer 단계를 실행)
#   -Stage installer  dist\MxZip 으로 설치 파일만
#   -Stage all        전부 (기본값)
# 기본 빌드는 인증서가 있어도 unsigned입니다. 로컬 테스트 서명은 -SignArtifacts를 명시한 경우에만 사용합니다.
# 타임스탬프는 넣지 않습니다(외부 서버로 해시를 보내지 않음). 공인 서명은 GitHub Actions + SignPath.
param(
    [ValidateSet("all", "app", "installer")][string]$Stage = "all",
    [switch]$SignArtifacts
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$cert = $null
if ($SignArtifacts) {
    $cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert -ErrorAction SilentlyContinue |
        Where-Object Subject -eq "CN=MxZip (self-signed test)" | Select-Object -First 1
    if (-not $cert) { throw "-SignArtifacts requested, but the MxZip test signing certificate is missing" }
}

function Sign($file) {
    if (-not $SignArtifacts) { Write-Output "서명 opt-in 없음 - unsigned 빌드: $file"; return }
    $s = Set-AuthenticodeSignature -FilePath $file -Certificate $cert -HashAlgorithm SHA256
    if ($s.Status -ne "Valid") { throw "서명 실패: $file ($($s.StatusMessage))" }
    Write-Output "서명 완료: $file"
}

# PyInstaller / ISCC log to stderr; in Windows PowerShell 5.1 that counts as an error record, so judge by exit code
function Run($exe, [string[]]$argv) {
    $ErrorActionPreference = "Continue"
    & $exe @argv 2>&1 | Select-Object -Last 1
    $code = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($code) { throw "$exe 실패 (exit $code)" }
}

Push-Location $root
try {
    $version = (python make_version_files.py).Trim()
    if ($Stage -in "all", "app") {
        & "$root\fetch_tools.ps1"  # tools\: 7-Zip compatibility reader, libarchive, mxzip_native (pinned)
        & "$root\nativeaccel\build.ps1" -OutputDirectory "$root\tools"
        cmd /c "`"$root\shell\build.cmd`" 2>nul" | Select-Object -Last 1
        if ($LASTEXITCODE) { throw "셸 확장 빌드 실패" }
        Sign "$root\shell\build\mxzipshell.dll"
        # build\menu: the Windows 11 menu package (signed when MXZIP_MENU_PFX[_B64] is set, see make_menu_package.py)
        python make_menu_package.py
        if ($LASTEXITCODE) { throw "Windows 11 메뉴 패키지 빌드 실패" }
        # setuptools is excluded: nothing needs it at run time, but bundled, its runtime hook imported it on
        # every launch (~0.15 s of the right-click delay).
        # --clean: a cached build\MxZip\MxZip.exe kept the old icon after MxZip.ico changed.
        Run python @("-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed", "--name", "MxZip",
            "--icon", "MxZip.ico", "--version-file", "build\version_info.txt", "--add-data", "MxZip.ico;.",
            "--add-data", "LICENSE;.", "--add-data", "build\menu;menu", "--hidden-import", "win11menu",
            "--add-binary", "shell\build\mxzipshell.dll;.", "--add-binary", "tools\7z.exe;tools",
            "--add-binary", "tools\7z.dll;tools", "--add-binary", "tools\libarchive.dll;tools",
            "--add-binary", "tools\mxzip_accel.dll;tools", "--add-data", "tools\7zip-pins.json;tools",
            "--add-binary", "tools\mxzip_native.dll;tools", "--add-binary", "tools\zpaq.exe;tools",
            "--add-data", "tools\licenses;tools\licenses",
            "--hidden-import", "archive_accel", "--hidden-import", "cliarchive", "--hidden-import", "nativearchive", "--hidden-import", "nativearchive_ffi",
            "--hidden-import", "nativearchive_libarchive", "--hidden-import", "nativearchive_legacy", "--hidden-import", "minifmt", "--hidden-import", "sevenzip_header",
            # loaded through runtimeconfig.lazy_import (a string), which PyInstaller cannot see
            "--hidden-import", "bz2", "--hidden-import", "gzip", "--hidden-import", "tarfile", "--hidden-import", "zipfile", "--hidden-import", "hashlib", "--hidden-import", "hmac", "--hidden-import", "shutil", "--hidden-import", "uuid", "--hidden-import", "tempfile", "--hidden-import", "warnings", "--hidden-import", "compression.zstd", "--hidden-import", "lzma", "--hidden-import", "lzmamt",
            "--exclude-module", "PySide6.QtWebEngineCore",
            "--exclude-module", "PySide6.QtQml", "--exclude-module", "PySide6.Qt3DCore",
            "--exclude-module", "setuptools", "--exclude-module", "pkg_resources",
            "--exclude-module", "_distutils_hack", "--hidden-import", "zpaqarchive", "--hidden-import", "mxzip_gui",
            "--hidden-import", "viewer_engine", "mxzip_main.py")
        Sign "$root\dist\MxZip\MxZip.exe"
        # MxZipViewer.exe: the WinForms archive window (framework-dependent .NET 9, ReadyToRun). Without the .NET
        # SDK it is left out, and archives keep opening in MxZip.exe (assoc.viewer_for checks for both).
        if (Get-Command dotnet -ErrorAction SilentlyContinue) {
            Run dotnet @("publish", "$root\winforms\MxZipViewer.csproj", "-c", "Release", "--self-contained", "false",
                "-o", "$root\dist\MxZip", "-p:Version=$version", "-nologo")
            Sign "$root\dist\MxZip\MxZipViewer.exe"
        } else {
            Write-Output "dotnet SDK 없음 - MxZipViewer.exe 없이 빌드 (압축 파일은 MxZip.exe 창으로 열림)"
        }
    }
    if ($Stage -in "all", "installer") {
        $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
            Where-Object { Test-Path $_ } | Select-Object -First 1
        if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe)가 없습니다" }
        Run $iscc @("/Q", "/DAppVersion=$version", "$root\installer\MxZip.iss")
        $setup = "$root\dist\MxZip-setup-$version.exe"
        Sign $setup
        # the updater checks this; CI writes it again after the installer is signed
        $hash = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
        [IO.File]::WriteAllText("$setup.sha256", "$hash  MxZip-setup-$version.exe`n")
        Write-Output "설치 파일: $setup"
    }
} finally { Pop-Location }
Write-Output "빌드 완료 ($version, $Stage)"
