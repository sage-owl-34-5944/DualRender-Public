import sys
sys.dont_write_bytecode = True
from dualrender import storage
try:
    storage.configure()
except (OSError, ValueError) as exc:
    raise SystemExit(str(exc))
from dualrender.automation import main
if __name__ == '__main__':
    raise SystemExit(main())
