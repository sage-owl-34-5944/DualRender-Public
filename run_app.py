import sys
sys.dont_write_bytecode = True
from dualrender import storage
try:
    storage.configure()
except (OSError, ValueError) as exc:
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, str(exc), 'Double Rendering Platform . Data disc not available', 16)
    raise SystemExit(1)
from dualrender.gui import main
if __name__ == '__main__':
    raise SystemExit(main())
