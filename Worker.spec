from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules
ROOT = Path(SPECPATH)
a = Analysis([str(ROOT/'run_worker.py')],pathex=[str(ROOT)],binaries=[],
    datas=[(str(ROOT/'dualrender'/'bridge.py'),'dualrender')],
    hiddenimports=collect_submodules('zeroconf')+['win32crypt','win32timezone'],
    excludes=['numpy','matplotlib','pandas','scipy','pytest','mcp','IPython','torch'])
pyz = PYZ(a.pure)
exe = EXE(pyz,a.scripts,a.binaries,a.datas,[],name='DualRender-Worker',console=False,upx=False)
