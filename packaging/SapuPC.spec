# PyInstaller build for Sapu PC (Windows, single .exe, no console window).
# Build:  .venv\Scripts\python.exe -m PyInstaller packaging\SapuPC.spec --noconfirm
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent

datas = [(str(ROOT / "frontend"), "frontend")]
binaries = []
hiddenimports = []

for pkg in ("webview", "pypdfium2", "pypdfium2_raw"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

datas += collect_data_files("docx") + collect_data_files("pptx")
hiddenimports += collect_submodules("uvicorn") + [
    "clr",
    "win32com.client",
    "pythoncom",
    "pywintypes",
    "send2trash",
]

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "_pytest", "tests", "tools"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="SapuPC",
    icon=str(ROOT / "packaging" / "sapu.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
    console=False,
    upx=False,
    runtime_tmpdir=None,
)
