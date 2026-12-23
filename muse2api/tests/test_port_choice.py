"""Cổng 18640 bị Windows giữ (WinError 10013) thì tự đổi cổng và ghi vào .env."""
import io
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools"), os.path.join(os.path.dirname(ROOT), "app")]
import layout
import make_extension


class PortChoiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = tmp.name
        self.env = os.path.join(self.base, ".env")

    def write(self, text):
        with open(self.env, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self):
        with open(self.env, encoding="utf-8") as f:
            return f.read()

    def blocked(self, *ports):
        return mock.patch.object(layout, "port_blocked", side_effect=lambda p: p in ports)

    def test_free_port_changes_nothing(self):
        self.write("MUSE2API_KEY=m2a_x\n")
        with self.blocked():
            self.assertEqual(layout.choose_port(self.base), 18640)
        self.assertEqual(self.read(), "MUSE2API_KEY=m2a_x\n")

    def test_blocked_port_moves_and_keeps_other_lines(self):
        self.write("# ghi chú\nMUSE2API_KEY=m2a_x\n")
        with self.blocked(18640, layout.SPARE_PORTS[0]):
            port = layout.choose_port(self.base)
        self.assertEqual(port, layout.SPARE_PORTS[1])
        self.assertEqual(layout._env_port(self.base), port)
        self.assertTrue(self.read().startswith("# ghi chú\nMUSE2API_KEY=m2a_x\n"))

    def test_existing_port_line_is_replaced(self):
        self.write("MUSE2API_PORT=18650\nMUSE2API_KEY=m2a_x\n")
        with self.blocked(18650):
            port = layout.choose_port(self.base)
        self.assertEqual(self.read(), f"MUSE2API_PORT={port}\nMUSE2API_KEY=m2a_x\n")

    def test_no_env_file_yet(self):
        with self.blocked(18640):
            port = layout.choose_port(self.base)
        self.assertEqual(self.read(), f"MUSE2API_PORT={port}\n")

    def test_busy_spare_is_skipped(self):
        with self.blocked(18640), mock.patch.object(layout, "_listening", side_effect=lambda p: p == layout.SPARE_PORTS[0]):
            self.assertEqual(layout.choose_port(self.base), layout.SPARE_PORTS[1])

    def test_only_permission_error_counts_as_blocked(self):
        with mock.patch.object(layout.socket, "socket") as sock:
            bind = sock.return_value.__enter__.return_value.bind
            for code in (13, 10013):        # Linux/macOS, Windows
                bind.side_effect = OSError(code, "bị giữ")
                self.assertTrue(layout.port_blocked(18640))
            bind.side_effect = OSError(10048, "đang dùng")
            self.assertFalse(layout.port_blocked(18640))

    def test_extension_tool_uses_real_env(self):
        with mock.patch.object(layout, "env_path", return_value=self.env):
            self.write("MUSE2API_KEY=m2a_x\nMUSE2API_PORT=28640\n")
            dst = os.path.join(self.base, "ext")
            with mock.patch.object(sys, "argv", ["x", dst]), mock.patch("builtins.print"):
                self.assertEqual(make_extension.main(), 0)
        with open(os.path.join(dst, "config.js"), encoding="utf-8") as f:
            self.assertIn("http://127.0.0.1:28640", f.read())

    def test_extension_zip_has_current_port_and_no_key(self):
        import app
        with mock.patch.object(app.CFG, "port", 28640):
            data = app.extension_zip().body
        cfg = zipfile.ZipFile(io.BytesIO(data)).read("muse2api-extension/config.js").decode("utf-8")
        self.assertIn("http://127.0.0.1:28640", cfg)
        self.assertNotIn("18640", cfg)
        self.assertNotIn("m2a_", cfg)

    def link(self, alive=False, proc=None):
        import muse2api_link as link
        self.write("MUSE2API_KEY=m2a_x\n")
        for name, value in (("find_dir", lambda: ROOT), ("_alive", lambda p: alive), ("_proc", proc),
                            ("_last_spawn", 0.0), ("_layout", lambda f: layout)):
            p = mock.patch.object(link, name, value); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(layout, "env_path", return_value=self.env); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(link, "_spawn", return_value=None); self.spawn = p.start(); self.addCleanup(p.stop)
        p = mock.patch("builtins.print"); p.start(); self.addCleanup(p.stop)
        return link

    def test_tool_spawns_on_new_port_and_calls_it(self):
        link = self.link()
        with self.blocked(18640):
            self.assertIsNone(link.ensure_running(wait=0))
        self.spawn.assert_called_once_with(ROOT, layout.SPARE_PORTS[0])
        self.assertEqual(link._conn()[1], layout.SPARE_PORTS[0])

    def test_tool_keeps_port_while_muse_alive_or_starting(self):
        link = self.link(alive=True)
        with self.blocked(18640):
            link.ensure_running(wait=0)
        self.spawn.assert_not_called()
        self.assertEqual(link._conn()[1], 18640)
        starting = mock.Mock(); starting.poll.return_value = None
        link = self.link(proc=starting)
        with self.blocked(18640):
            link.ensure_running(wait=0)
        self.assertEqual(link._conn()[1], 18640)


if __name__ == "__main__":
    unittest.main()
