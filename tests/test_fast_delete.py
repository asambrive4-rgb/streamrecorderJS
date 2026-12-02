import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app import file_release


class FastDeleteTests(unittest.TestCase):
    def test_force_delete_does_not_block_on_lock(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.mp4"
            p.write_bytes(b"x")
            calls = {"n": 0}
            real = file_release._try_unlink

            def fake(path):
                calls["n"] += 1
                if calls["n"] <= 2:
                    return PermissionError("locked")
                return real(path)

            with mock.patch.object(file_release, "_try_unlink", fake), \
                    mock.patch.object(file_release, "_kill_tool_holders", lambda _p: None):
                t0 = time.time()
                ok, err = file_release.force_delete(p)
                self.assertLess(time.time() - t0, 0.5)
                self.assertEqual((ok, err), (False, None))
                self.assertTrue(file_release.is_pending_delete(p))
                for _ in range(40):
                    if not p.exists():
                        break
                    time.sleep(0.1)
                self.assertFalse(p.exists())
                time.sleep(0.1)
                self.assertFalse(file_release.is_pending_delete(p))

    def test_force_delete_immediate(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "b.mp4"
            p.write_bytes(b"x")
            self.assertEqual(file_release.force_delete(p), (True, None))
            self.assertFalse(file_release.is_pending_delete(p))


if __name__ == "__main__":
    unittest.main()
