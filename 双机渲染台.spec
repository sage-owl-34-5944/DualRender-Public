# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

ROOT = Path(SPECPATH)

from runpy import run_path
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32 import versioninfo as vi

release = run_path(str(ROOT / "dualrender" / "__init__.py"))
version = release["VERSION"]
name = release["APP"]
numeric = tuple(map(int, version.split("."))) + (0,)
resource = vi.VSVersionInfo(
    ffi=vi.FixedFileInfo(filevers=numeric, prodvers=numeric, fileType=1, OS=0x40004),
    kids=[
        vi.StringFileInfo([vi.StringTable("080404B0", [
            vi.StringStruct("FileDescription", name),
            vi.StringStruct("FileVersion", version),
            vi.StringStruct("ProductName", name),
            vi.StringStruct("ProductVersion", version),
            vi.StringStruct("OriginalFilename", name + ".exe"),
        ])]),
        vi.VarFileInfo([vi.VarStruct("Translation", [2052, 1200])])
    ],
)

a = Analysis(
    [str(ROOT / 'run_app.py')],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ROOT / "dualrender" / "bridge.py"),"dualrender"),(str(ROOT / 'scripts' / 'DirectLink.ps1'), 'scripts')],
    hiddenimports=collect_submodules("zeroconf") + ["win32crypt", "win32timezone"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    contents_directory="_gui",
    name='双机渲染台',
    version=resource,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name="双机渲染台")
