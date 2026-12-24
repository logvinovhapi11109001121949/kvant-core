import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

KC_DIR = Path(__file__).resolve().parent.parent / "kc"
FULL_OS = (KC_DIR / "FULL_OS.flag").is_file()

# Подстроки имён сервисов, которые не должны стартовать в headless-профиле K0.
DENY_SUBSTR = ("zygote", "surfaceflinger", "system_server")

SERVICE_RE = re.compile(r"^service\s+(\S+)")
INDENT_RE = re.compile(r"^[ \t]")


def find_block_end(lines, start):
    """Индекс последней строки блока сервиса, начинающегося на start."""
    i = start + 1
    while i < len(lines):
        s = lines[i].strip()
        if s and not INDENT_RE.match(lines[i]):
            return i - 1
        i += 1
    return len(lines) - 1


def patch_file(path: Path, dry_run: bool):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        print(f"skip {path}: {e}")
        return []

    lines = text.splitlines()
    out = []
    patched = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        m = SERVICE_RE.match(stripped) if stripped and not stripped.startswith("#") else None
        out.append(line)
        if m:
            name = m.group(1)
            end = find_block_end(lines, i)
            already = any(lines[j].strip() == "disabled" for j in range(i + 1, end + 1))
            if any(s in name for s in DENY_SUBSTR):
                if not already:
                    out.append("    disabled")
                    patched.append(name)
                else:
                    patched.append(name + " (already disabled)")
        i += 1

    if patched and not dry_run:
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return patched


def inject_kvant_layer(mount: Path, dry_run: bool):
    """K-C: вшить слой KVANT (W-338a v3) из scripts/kc, если он есть в репо."""
    boot = KC_DIR / "kvant-boot-sys.sh"
    keeper = KC_DIR / "kquant-keeper"
    soul = KC_DIR / "soul"
    rc = KC_DIR / "kvant_boot.rc"
    need = [boot, keeper, rc, soul / "autonomy.yaml", soul / "VERSION", soul / "kvant.prop"]
    missing = [str(p) for p in need if not p.is_file()]
    if missing:
        if dry_run:
            print(f"K-C: слой в репо неполный, пропускаю (нет: {', '.join(missing)})")
        return False

    if dry_run:
        print("K-C: слой готов 