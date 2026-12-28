"""Check the English UI dictionary against the strings used in the frontend.

Lists the t()/tn()/plural() string literals that have no English entry, the
entries nothing uses any more, and placeholders that differ between a French
key and its translation. Exit code 1 when a string is missing.

    python tools/i18n_check.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

FRONT = Path(__file__).resolve().parent.parent / "frontend"
SOURCES = ["app.js", "onboarding.js", "extras.js", "volume.js", "index.html"]
DICTS = ["i18n-en.js", "i18n-en-onboarding.js", "i18n-en-extras.js", "i18n-en-server.js",
         "i18n-en-volume.js"]

_STR = r'"((?:[^"\\]|\\.)*)"'
_T = re.compile(r'\bt\(\s*' + _STR)
_TN = re.compile(r'\btn\(\s*[^,]+,\s*' + _STR + r'\s*,\s*' + _STR)
_PLURAL = re.compile(r'\bplural\(\s*[^,]+,\s*' + _STR + r'(?:\s*,\s*' + _STR + r')?')
_ATTR = re.compile(r'data-i18n(?:-title|-aria|-placeholder)?=' + _STR)
_ENTRY = re.compile(r'^\s*' + _STR + r'\s*:\s*' + _STR + r'\s*,?\s*$', re.MULTILINE)
_PH = re.compile(r'\{(\w+)\}')


def _un(s: str) -> str:
    return s.encode("utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8") \
        if "\\" in s else s


def used_keys() -> set[str]:
    keys: set[str] = set()
    for name in SOURCES:
        text = (FRONT / name).read_text(encoding="utf-8")
        keys |= {_un(m.group(1)) for m in _T.finditer(text)}
        keys |= {_un(m.group(1)) for m in _ATTR.finditer(text)}
        for m in _TN.finditer(text):
            keys |= {_un(m.group(1)), _un(m.group(2))}
        for m in _PLURAL.finditer(text):
            one = _un(m.group(1))
            keys |= {one, _un(m.group(2)) if m.group(2) else one + "s"}
    keys.discard("")
    return keys


def dictionary() -> dict[str, str]:
    out: dict[str, str] = {}
    for name in DICTS:
        for m in _ENTRY.finditer((FRONT / name).read_text(encoding="utf-8")):
            out[_un(m.group(1))] = _un(m.group(2))
    return out


def main() -> int:
    used, en = used_keys(), dictionary()
    missing = sorted(used - en.keys())
    unused = sorted(en.keys() - used)
    bad_ph = sorted(k for k, v in en.items() if set(_PH.findall(k)) != set(_PH.findall(v)))
    print(f"{len(used)} strings used, {len(en)} translated")
    for title, items in (("MISSING", missing), ("PLACEHOLDER MISMATCH", bad_ph),
                         ("unused (server messages are expected here)", unused)):
        if items:
            print(f"\n{title} ({len(items)}):")
            for k in items:
                print("  " + k)
    return 1 if missing or bad_ph else 0


if __name__ == "__main__":
    sys.exit(main())
