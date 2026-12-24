#!/usr/bin/env python3
"""W-342 (r15): визуальная оболочка в сборке — bootanimation v2 + APK visual shell.

Вызывается из scripts/k0/patch_denylist.py (единственная точка входа CI):
.github/workflows не правится (правило r10). Fail-soft: опциональные артефакты
W-342 при отсутствии или ошибке — WARN и продолжение; образ остаётся валидным.
Секретов не содержит (правило 0.4).

Использование: python3 w342_install.py <mnt> [--dry-run]
"""
import argparse
import base64
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path

SRC = Path(__file__).resolve().parent


def die(msg):
    print(f"FAIL: {msg}")
    sys.exit(1)


def install(src: Path, dst: Path, mode: int):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    os.chmod(dst, mode)
    try:
        os.chown(dst, 0, 0)
    except PermissionError:
        print("WARN: chown не удался (нет root) — владелец не сменён")
    print(f"installed {dst} ({oct(mode)}, {dst.stat().st_size} Б)")


def sysroot(mnt: Path) -> Path:
    return mnt / "system" if (mnt / "system").is_dir() else mnt


def bootanim_v2(mnt: Path, dry: bool):
    """W-3