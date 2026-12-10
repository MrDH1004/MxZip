"""Windows 11 Explorer menu, two ways (환경설정 > 탐색기):

- the new menu: a sparse package (MxZip.ContextMenu, built by make_menu_package.py) registers mxzipshell.dll's
  IExplorerCommand, so "MxZip >" shows without "더 많은 옵션 표시". Windows installs only a package whose signer it
  trusts: MxZip's certificate is added to the machine's Trusted People once (one UAC prompt), then the package is
  registered per user. Without the signed package (a build without the certificate) only developer mode can
  register it.
- the classic menu: the per-user switch Explorer reads at start ({86ca1aa0...}\\InprocServer32 = ""), which
  shows the Windows 10 menu with every program's items. Explorer restarts to apply it.

State lives in HKCU\\Software\\MxZipMenu, which outlives shell_unregister (that drops Software\\MxZip).
"""
import hashlib
import os
import shutil
import subprocess
import sys
import time
import winreg

PACKAGE = "MxZip.ContextMenu"
CLASSIC_ROOT = r"Software\Classes\CLSID\{86ca1aa0-34aa-4e8b-a509-50c905bae2a2}"
CLASSIC_KEY = CLASSIC_ROOT + r"\InprocServer32"
STATE_KEY = r"Software\MxZipMenu"
TRUSTED_PEOPLE = r"SOFTWARE\Microsoft\SystemCertificates\TrustedPeople\Certificates"
NO_WINDOW = 0x08000000


class MenuError(Exception):
    """A step failed; the message is meant for the user."""


def _state(name: str) -> int:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STATE_KEY) as k:
            return int(winreg.QueryValueEx(k, name)[0])
    except (OSError, ValueError):
        return 0


def _set_state(name: str, value: int):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, STATE_KEY) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, value)


# ----- classic menu -----
def classic_on() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CLASSIC_KEY) as k:
            return winreg.QueryValueEx(k, "")[0] == ""
    except OSError:
        return False


def set_classic(on: bool, restart: bool = True):
    if on:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, CLASSIC_KEY) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "")
        _set_state("ClassicByMxZip", 1)
    else:
        for key in (CLASSIC_KEY, CLASSIC_ROOT):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
            except FileNotFoundError:
                pass
        _set_state("ClassicByMxZip", 0)
    if restart:
        restart_explorer()


def restart_explorer():
    """Explorer reads the menu switch only when it starts. Open folder windows close."""
    subprocess.run(["taskkill", "/f", "/im", "explorer.exe"], capture_output=True, creationflags=NO_WINDOW)
    time.sleep(1.0)
    subprocess.Popen([os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")])


# ----- new menu (sparse package) -----
def _resource_dir() -> str:
    """build/menu (make_menu_package.py) in the bundle or next to the source."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for d in (os.path.join(base, "menu"), os.path.join(base, "build", "menu")):
        if os.path.exists(os.path.join(d, "AppxManifest.xml")):
            return d
    return ""


def package_files():
    """(msix, cer, manifest folder): msix and cer are "" in a build without the certificate."""
    d = _resource_dir()
    if not d:
        return "", "", ""
    msix, cer = os.path.join(d, "MxZip-menu.msix"), os.path.join(d, "MxZip-menu.cer")
    if not (os.path.exists(msix) and os.path.exists(cer)):
        msix = cer = ""
    return msix, cer, d


def available() -> bool:
    """Windows 11 (build 22000+) and something to register."""
    return sys.getwindowsversion().build >= 22000 and bool(package_files()[2])


def _powershell(script: str, **env) -> subprocess.CompletedProcess:
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                           "-Command", script], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=NO_WINDOW, env=dict(os.environ, **env))


def modern_on() -> bool:
    """The user turned the new menu on (and it was registered then)."""
    return bool(_state("Modern"))


def installed() -> bool:
    r = _powershell(f"if (Get-AppxPackage -Name {PACKAGE}) {{ 'yes' }}")
    return "yes" in r.stdout


def cert_thumbprint(cer: str) -> str:
    with open(cer, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest().upper()


def cert_trusted(cer: str) -> bool:
    try:
        winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, TRUSTED_PEOPLE + "\\" + cert_thumbprint(cer)).Close()
        return True
    except OSError:
        return False


def trust_cert(cer: str):
    """certutil -addstore TrustedPeople, elevated: the one step that needs administrator rights."""
    import ctypes
    from ctypes import wintypes

    class SEI(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    sei = SEI(cbSize=ctypes.sizeof(SEI), fMask=0x40, lpVerb="runas", lpFile="certutil.exe",  # NOCLOSEPROCESS
              lpParameters=f'-f -addstore TrustedPeople "{cer}"', nShow=0)
    shell32, kernel32 = ctypes.WinDLL("shell32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    if not shell32.ShellExecuteExW(ctypes.byref(sei)):
        if ctypes.get_last_error() == 1223:  # ERROR_CANCELLED: the UAC prompt was declined
            raise MenuError("관리자 승인이 취소되었습니다.")
        raise MenuError(f"인증서를 등록하지 못했습니다. (오류 {ctypes.get_last_error()})")
    kernel32.WaitForSingleObject(sei.hProcess, 60000)
    code = wintypes.DWORD()
    kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code))
    kernel32.CloseHandle(sei.hProcess)
    if code.value or not cert_trusted(cer):
        raise MenuError(f"인증서를 등록하지 못했습니다. (certutil {code.value})")


def _external_dir(dll: str) -> str:
    """A copy of mxzipshell.dll per build, outside the install folder: Explorer keeps it loaded, and an update
    must still be able to replace the installed files."""
    from mxzip_gui import _real_local_appdata
    with open(dll, "rb") as f:
        data = f.read()
    root = os.path.join(_real_local_appdata(), "MxZip", "shell")
    d = os.path.join(root, "menu-" + hashlib.sha256(data).hexdigest()[:12])
    os.makedirs(d, exist_ok=True)
    target = os.path.join(d, "mxzipshell.dll")
    if not os.path.exists(target):
        with open(target + ".tmp", "wb") as f:
            f.write(data)
        os.replace(target + ".tmp", target)
    return d


def _remove_old_dirs(keep: str):
    root = os.path.dirname(keep)
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if name.startswith("menu-") and path != keep:
            shutil.rmtree(path, ignore_errors=True)  # one Explorer still has loaded stays until it unloads


def _remove_package():
    _powershell(f"Get-AppxPackage -Name {PACKAGE} | Remove-AppxPackage")


def enable(interactive: bool = True):
    """Register the package (again). interactive: may ask for the UAC prompt that trusts the certificate;
    the installer's refresh passes False and only re-registers on a PC that trusts it already."""
    from mxzip_gui import shell_dll_source
    msix, cer, folder = package_files()
    dll = shell_dll_source()
    if not folder or not dll:
        raise MenuError("이 빌드에는 Windows 11 메뉴 구성 요소가 없습니다.")
    ext = _external_dir(dll)
    if msix:
        if not cert_trusted(cer):
            if not interactive:
                raise MenuError("MxZip 인증서가 신뢰되지 않았습니다.")
            trust_cert(cer)
        _remove_package()  # the same version from another folder cannot be added over itself
        r = _powershell("Add-AppxPackage -Path $env:MXZIP_MSIX -ExternalLocation $env:MXZIP_EXT -ErrorAction Stop",
                        MXZIP_MSIX=msix, MXZIP_EXT=ext)
    else:  # no signed package: developer mode registers the manifest as it is
        _remove_package()
        r = _powershell("Add-AppxPackage -Register (Join-Path $env:MXZIP_DIR 'AppxManifest.xml') "
                        "-ExternalLocation $env:MXZIP_EXT -ErrorAction Stop", MXZIP_DIR=folder, MXZIP_EXT=ext)
    if r.returncode:
        detail = (r.stderr or r.stdout).strip().splitlines()
        hint = "" if msix else "\n개발자 모드가 필요합니다."
        raise MenuError("Windows 11 메뉴에 등록하지 못했습니다." + hint + (f"\n{detail[0][:160]}" if detail else ""))
    _remove_old_dirs(ext)
    _set_state("Modern", 1)


def disable():
    _remove_package()
    _set_state("Modern", 0)


def refresh():
    """--register-shell (install / update): keep the package on the new build when the user had turned it on."""
    if not modern_on():
        return
    try:
        enable(interactive=False)
    except (MenuError, OSError) as e:
        import appcore
        appcore.log_exception(e)


def remove_all():
    """Uninstall: drop the package, and the classic-menu switch when MxZip set it (applies at the next sign-in)."""
    try:
        if modern_on() or installed():
            _remove_package()
        if _state("ClassicByMxZip"):
            set_classic(False, restart=False)
    finally:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, STATE_KEY)
        except OSError:
            pass


def main(args) -> int:
    """--modern-menu on|off, --classic-menu on|off (scripts and tests)."""
    flag, value = args[0], (args[1].lower() if len(args) > 1 else "on") in ("on", "1", "true")
    try:
        if flag == "--modern-menu":
            enable() if value else disable()
        else:
            set_classic(value)
    except MenuError as e:
        print(e, file=sys.stderr)
        return 1
    return 0
