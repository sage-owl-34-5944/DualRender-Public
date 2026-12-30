"""Read-only C-drive guards, simulated legacy settings and temporary non-C paths."""
import json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from dualrender import storage, control, outputs, core, checks, gui

@unittest.skipUnless(os.name == 'nt', 'Windows drive policy')
class NoC(unittest.TestCase):

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.p = Path(d.name)
        self.assertFalse(storage.on_c(self.p))

    def test_legacy_cache_only(self):
        s = {'host_root': 'E:/jobs', 'worker_cache': 'C:/Users/xyz/app/cache', 'output_root': 'D: / Preview', 'partner': {'id': 'xyz'}}
        new = storage.defaults(s, self.p / 'cache', self.p / 'jobs')
        self.assertEqual(new['worker_cache'], str(self.p / 'cache'))
        self.assertEqual(new['host_root'], s['host_root'])
        self.assertEqual(new['partner'], s['partner'])
        self.assertEqual(new['output_root'], s['output_root'])
        self.assertEqual(storage.defaults(new, 'cache', 'host'), new)

    def test_reject_c_and_relative(self):
        for bad in ('C:/', 'c:/temp', 'C:temp', '..', '', str(Path('C:/Windows') / '../Temp')):
            with self.assertRaises(ValueError):
                storage.writable_path(bad)
        for f in [outputs.normalize, lambda path: core.Worker(None, path, None), lambda path: core.Coordinator(path), lambda path: checks.preflight(path, driver='shot')]:
            with self.assertRaisesRegex(ValueError, 'C drive'):
                f('C:/')
        with self.assertRaisesRegex(ValueError, 'C drive'):
            outputs.frames(self.p, {'job': 'a' * 16, 'output_root': 'C:/temp'}, check=True)

    def test_junction_destination(self):
        with patch.object(Path, 'resolve', return_value=Path('C:/Windows')):
            with self.assertRaises(ValueError):
                storage.writable_path(self.p)

    def test_non_c_tmp(self):
        with patch.dict(os.environ, LOCALAPPDATA=str(self.p)), patch.object(tempfile, 'tempdir', None):
            storage.configure()
            self.assertTrue(control.location().is_relative_to(self.p))
            with tempfile.TemporaryDirectory() as td:
                self.assertTrue(Path(td).is_relative_to(self.p))
            for name in ('TEMP', 'TMP', 'TMPDIR'):
                self.assertEqual(os.environ[name], tempfile.tempdir)

    def test_worker_env(self):
        env = storage.worker_env(self.p)
        for k in ('TEMP', 'TMP', 'APPDATA', 'LOCALAPPDATA', 'TMPDIR', 'OPTIX_CACHE_PATH', 'CUDA_CACHE_PATH', 'BLENDER_USER_CONFIG'):
            self.assertEqual(Path(env[k]), self.p)

    def test_single_drive(self):
        import ctypes
        with patch.dict(os.environ, LOCALAPPDATA='C:/Users/test/AppData/Local'), patch.object(ctypes.windll.kernel32, 'GetDriveTypeW', return_value=1):
            with self.assertRaises(OSError):
                storage.data_dir()

    def test_alternate_drive(self):
        import ctypes
        with patch.dict(os.environ, LOCALAPPDATA='C:/Users/test/AppData/Local'), patch.object(ctypes.windll.kernel32, 'GetDriveTypeW', side_effect=lambda s: 3 if s.startswith('E:') else 1):
            self.assertEqual(storage.data_dir().drive, 'E:')
