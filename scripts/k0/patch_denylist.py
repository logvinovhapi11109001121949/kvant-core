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
        print("K-C: слой готов к вшиванию (dry-run образ не меняет)")
        return True

    sysdir = mount / "system" if (mount / "system").is_dir() else mount
    if not sysdir.is_dir():
        print(f"FAIL: нет {sysdir} — это system-образ GSI?")
        sys.exit(1)
    kv = sysdir / "kvant"
    (kv / "soul").mkdir(parents=True, exist_ok=True)

    def inst(s, d, mode):
        shutil.copyfile(s, d)
        os.chmod(d, mode)
        os.chown(d, 0, 0)
        print(f"installed {d} ({oct(mode)})")

    inst(boot, kv / "kvant-boot.sh", 0o755)
    inst(keeper, sysdir / "bin" / "kquant-keeper", 0o755)
    for f in ("VERSION", "autonomy.yaml", "kvant.prop"):
        inst(soul / f, kv / "soul" / f, 0o644)
    inst(rc, sysdir / "etc" / "init" / "kvant_boot.rc", 0o644)

    # r12 (W-340): голосовой контур + флаг FULL_OS (мягкая установка — новые
    # артефакты не обязательны для вшитого слоя r11-совместимости).
    voice_rc = KC_DIR / "kvant_voice.rc"
    voice_boot = KC_DIR / "voice_boot.sh"
    flag = KC_DIR / "FULL_OS.flag"
    if voice_rc.is_file():
        inst(voice_rc, sysdir / "etc" / "init" / "kvant_voice.rc", 0o644)
    else:
        print("WARN: kvant_voice.rc нет в репо — голосовой контур r12 не вшивается")
    if voice_boot.is_file():
        inst(voice_boot, kv / "voice_boot.sh", 0o755)
    else:
        print("WARN: voice_boot.sh нет в репо — контур r12 не вшивается")
    # Флаг FULL_OS вшивается только если сборка FULL_OS (флаг определяет режим).
    if flag.is_file():
        inst(flag, kv / "FULL_OS.flag", 0o644)
        print("K-C: FULL_OS.flag вшит в /system/kvant (режим полной ОС)")
    else:
        print("K-C: спайк-режим — FULL_OS.flag не вшивается")

    for c in (
        kv / "kvant-boot.sh",
        sysdir / "bin" / "kquant-keeper",
        kv / "soul" / "autonomy.yaml",
        sysdir / "etc" / "init" / "kvant_boot.rc",
    ):
        if not c.is_file():
            print(f"FAIL: после инжекта не появился {c}")
            sys.exit(1)

    print("OK: слой KVANT (K-C) вшит: /system/kvant, /system/bin/kquant-keeper, kvant_boot.rc")
    return True


def try_download_bootanim(out: Path):
    """K-D: скачать оригинальный bootanimation по публичному ключу Диска."""
    key_file = KC_DIR / "bootanim_key.txt"
    if not key_file.is_file():
        return None
    key = key_file.read_text().strip()
    if not key:
        return None
    req = subprocess.run(
        ["c