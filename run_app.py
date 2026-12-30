import sys
sys.dont_write_bytecode=True
from dualrender import storage
try:
    storage.configure()
except (OSError,ValueError) as exc:
    import ctypes
    ctypes.windll.user32.MessageBoxW(None,str(exc),"双机渲染台 · 数据盘不可用",16)
    raise SystemExit(1)
from dualrender.gui import main

if __name__ == "__main__":
    raise SystemExit(main())
