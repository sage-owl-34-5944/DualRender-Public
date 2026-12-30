import tempfile
import unittest
from pathlib import Path
from dualrender import storage,projects

class EnglishCompatibilityTests(unittest.TestCase):
    def test_legacy_preset_types(self):
        self.assertEqual(projects.normalize_kind(chr(0x955c)+chr(0x5934)+chr(0x9a71)+chr(0x52a8)+"\uff08film.py\uff09"),projects.SHOT)
        self.assertEqual(projects.normalize_kind("Frame rendering"),projects.GENERIC)
    def test_legacy_layout_without_moving_data(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            names=("\u4e34\u65f6\u7f13\u5b58","\u6e32\u67d3\u6210\u679c","\u4efb\u52a1\u8bb0\u5f55")
            for n in names:(root/n).mkdir()
            paths=storage.layout(root)
            self.assertEqual(tuple(p.name for p in paths[1:]), names)
            self.assertFalse((root/"Results").exists())
