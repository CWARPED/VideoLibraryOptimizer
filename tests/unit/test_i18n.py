"""Every UI string has an English translation (see tools/i18n_check.py)."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _checker():
    spec = importlib.util.spec_from_file_location("i18n_check", ROOT / "tools" / "i18n_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_ui_string_without_translation():
    chk = _checker()
    used, en = chk.used_keys(), chk.dictionary()
    assert len(used) > 500  # the extraction still finds the strings
    assert sorted(used - en.keys()) == []


def test_placeholders_match_between_french_and_english():
    chk = _checker()
    ph = re.compile(r"\{(\w+)\}")
    bad = [k for k, v in chk.dictionary().items() if set(ph.findall(k)) != set(ph.findall(v))]
    assert bad == []


def test_every_script_of_the_page_exists():
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    scripts = re.findall(r'<script src="([^"]+)"', html)
    assert "i18n.js" in scripts and scripts.index("i18n.js") < scripts.index("app.js")
    assert scripts.index("app.js") < scripts.index("extras.js")
    for name in scripts:
        assert (ROOT / "frontend" / name).is_file(), name
