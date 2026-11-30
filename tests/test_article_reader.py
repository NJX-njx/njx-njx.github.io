"""Exercise the reader's pure geometry via the existing unittest CI entry."""
from pathlib import Path
import shutil
import subprocess
import unittest

class ReaderGeometryTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node is required for reader geometry tests")
    def test_reader_geometry(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(["node", "--test", "tests/article_reader.mjs"], cwd=root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
