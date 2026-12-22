"""Packaging: the web UI (frontend/) ships inside the wheel as ``vlo.webui``.

Everything else is declared in pyproject.toml.
"""

from setuptools import find_packages, setup

setup(
    packages=[*find_packages(where="backend"), "vlo.webui"],
    package_dir={"": "backend", "vlo.webui": "frontend"},
    package_data={"vlo.webui": ["*"]},
)
