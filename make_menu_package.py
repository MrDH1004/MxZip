"""Builds build/menu: the sparse package that puts MxZip in Windows 11's own Explorer context menu.

Always writes AppxManifest.xml and logo.png (enough for a developer-mode registration). With a signing certificate
it also packs and signs MxZip-menu.msix and exports the public MxZip-menu.cer, which MxZip trusts (one UAC prompt)
before it registers the package on a normal PC:
  MXZIP_MENU_PFX           path of the .pfx, or MXZIP_MENU_PFX_B64 with the .pfx in base64 (GitHub secret)
  MXZIP_MENU_PFX_PASSWORD  its password
The certificate's subject must equal PUBLISHER. Without one the package is left out and the menu option needs
Windows developer mode.
"""
import base64
import glob
import os
import subprocess
import sys
import tempfile

from version import __version__

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "build", "menu")
PUBLISHER = "CN=MxZip"


def package_version(version: str) -> str:
    """"1.0.14" -> "1.0.14.0": an MSIX version has four parts."""
    parts = (version.split("-")[0].split(".") + ["0", "0", "0", "0"])[:4]
    return ".".join(str(int(p)) for p in parts)


def manifest(version: str) -> str:
    with open(os.path.join(ROOT, "shell", "package", "AppxManifest.xml"), encoding="utf-8") as f:
        text = f.read()
    return text.replace("@PUBLISHER@", PUBLISHER).replace("@VERSION@", package_version(version))


def sdk_tool(name: str) -> str:
    found = sorted(glob.glob(os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                                          "Windows Kits", "10", "bin", "10.*", "x64", name)))
    return found[-1] if found else ""


def run(argv):
    result = subprocess.run(argv, capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f"{os.path.basename(argv[0])} failed ({result.returncode}):\n{result.stdout}{result.stderr}")


def main() -> int:
    from PIL import Image
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "AppxManifest.xml"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(manifest(__version__))
    Image.open(os.path.join(ROOT, "MxZip.png")).convert("RGBA").resize((150, 150)).save(os.path.join(OUT, "logo.png"))
    msix, cer = os.path.join(OUT, "MxZip-menu.msix"), os.path.join(OUT, "MxZip-menu.cer")
    for stale in (msix, cer):
        if os.path.exists(stale):
            os.remove(stale)
    password = os.environ.get("MXZIP_MENU_PFX_PASSWORD", "")
    pfx = os.environ.get("MXZIP_MENU_PFX", "")
    temp = None
    if not pfx and os.environ.get("MXZIP_MENU_PFX_B64"):
        temp = tempfile.NamedTemporaryFile(suffix=".pfx", delete=False)
        temp.write(base64.b64decode(os.environ["MXZIP_MENU_PFX_B64"]))
        temp.close()
        pfx = temp.name
    try:
        if not pfx:
            print("menu package: no certificate - manifest only (developer mode)")
            return 0
        makeappx, signtool = sdk_tool("makeappx.exe"), sdk_tool("signtool.exe")
        if not makeappx or not signtool:
            raise SystemExit("menu package: Windows SDK makeappx.exe / signtool.exe not found")
        stage = tempfile.mkdtemp()
        for name in ("AppxManifest.xml", "logo.png"):
            with open(os.path.join(OUT, name), "rb") as src, open(os.path.join(stage, name), "wb") as dst:
                dst.write(src.read())
        run([makeappx, "pack", "/o", "/nv", "/d", stage, "/p", msix])
        run([signtool, "sign", "/q", "/fd", "SHA256", "/f", pfx, "/p", password, msix])
        script = ("$c = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2("
                  "$env:PFX, $env:PW); if ($c.Subject -ne $env:PUB) { exit 3 }; "
                  "[IO.File]::WriteAllBytes($env:CER, $c.Export('Cert'))")
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                env=dict(os.environ, PFX=pfx, PW=password, CER=cer, PUB=PUBLISHER))
        if result.returncode:
            raise SystemExit(f"menu package: certificate export failed ({result.returncode}); "
                             f"its subject must be {PUBLISHER}")
        print(f"menu package: {msix}")
        return 0
    finally:
        if temp:
            os.remove(temp.name)


if __name__ == "__main__":
    sys.exit(main())
