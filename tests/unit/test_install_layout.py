"""Where data lives: next to the code in a source/portable tree, in the
user's data folder once installed with pip/pipx."""

from __future__ import annotations

from pathlib import Path

from vlo import config
from vlo.oscompat import user_data_dir


def test_source_tree_keeps_data_next_to_the_code():
    root = Path(config.__file__).resolve().parents[2]
    assert config.data_root(root) == root  # this repo has frontend/ at its root


def test_installed_package_uses_the_user_data_dir(tmp_path):
    site = tmp_path / "lib" / "site-packages"  # no frontend/ beside the package
    site.mkdir(parents=True)
    assert config.data_root(site) == user_data_dir()


def test_user_data_dir_is_absolute_and_named():
    d = user_data_dir()
    assert d.is_absolute() and "videolibraryoptimizer" in d.name.lower()


def test_frontend_dir_falls_back_to_packaged_copy(tmp_path):
    from vlo import main
    pkg = tmp_path / "vlo"
    (pkg / "webui").mkdir(parents=True)
    assert main.frontend_dir(tmp_path / "nowhere", pkg) == pkg / "webui"
    (tmp_path / "frontend").mkdir()
    assert main.frontend_dir(tmp_path, pkg) == tmp_path / "frontend"


def test_second_launch_detects_the_running_instance():
    """A second double-click must open the browser, not crash on the busy port."""
    import http.server
    import threading

    from vlo.main import already_running

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"status":"ok"}' if self.path == "/api/health" else b"{}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        assert already_running("127.0.0.1", port) is True
        assert already_running("0.0.0.0", port) is True  # listens everywhere: probe loopback
    finally:
        srv.shutdown()
        srv.server_close()
    assert already_running("127.0.0.1", port) is False
