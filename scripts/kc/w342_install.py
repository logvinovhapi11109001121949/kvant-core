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
    """W-342a: фирменная анимация Obsidian & Amber (270 кадров, ZIP_STORED).

    Полный рендер ~26 МиБ — помещается в бюджет свободных блоков ext4 после
    удаления K-D анимации (42 МиБ). Память: GitHub runner 7 ГиБ.
    """
    gen = SRC / "bootanim_v2" / "gen_bootanimation_v2.py"
    if not gen.is_file():
        print("WARN: scripts/kc/bootanim_v2 отсутствует — анимация v2 не вшита")
        return
    if dry:
        print("W-342a: bootanimation v2 (1440x3200@60, part0=90 part1=180) — dry-run")
        return
    try:
        try:
            import PIL  # noqa: F401
        except Exception:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "--quiet", "--user", "Pillow"],
                check=True, timeout=300,
            )
        out = SRC / "bootanim_v2" / "out"
        subprocess.run([sys.executable, str(gen), "--out", str(out)], check=True, timeout=1800)
    except Exception as e:  # noqa: BLE001
        print(f"WARN: bootanimation v2 не сгенерирован ({e}) — оставляю K-D анимацию")
        return
    src = out / "bootanimation.zip"
    if not src.is_file():
        print("WARN: bootanimation.zip v2 не найден — оставляю K-D анимацию")
        r