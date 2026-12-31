"""Omit the unused Pillow ImageMath modules until a fixed release is available."""

import argparse
import sys
import sysconfig
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site_packages", nargs="?", type=Path, help="pip --target directory (default: active venv)")
    args = parser.parse_args()
    site_packages = args.site_packages
    if site_packages is None:
        if sys.prefix == sys.base_prefix:
            parser.error("use a virtual environment or pass a pip --target directory")
        site_packages = Path(sysconfig.get_path("platlib"))

    pil = site_packages / "PIL"
    if not (pil / "__init__.py").is_file():
        parser.error(f"no installed Pillow package at {pil}")

    for pattern in (
        "ImageMath.py",
        "ImageMath.pyc",
        "_imagingmath.*",
        "__pycache__/ImageMath.*.pyc",
        "__pycache__/_imagingmath.*.pyc",
    ):
        for path in pil.glob(pattern):
            path.unlink()


if __name__ == "__main__":
    main()