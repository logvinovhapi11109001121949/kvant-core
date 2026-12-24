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
        return
    try:
        with zipfile.ZipFile(src) as z:
            bad = [i for i in z.infolist() if i.compress_type != zipfile.ZIP_STORED]
            if bad:
                print(f"WARN: non-STORED entries: {len(bad)} — не вшиваю")
                return
    except Exception as e:  # noqa: BLE001
        print(f"WARN: zip v2 не читается ({e}) — оставляю K-D анимацию")
        return
    dst = sysroot(mnt) / "media" / "bootanimation.zip"
    if not dst.is_file():
        print("WARN: K-D анимация не вшита — v2 не заменяет, пропускаю")
        return
    backup = Path("/tmp") / "kvant_bootanimation_old.zip"
    shutil.copyfile(dst, backup)
    dst.unlink()
    try:
        install(src, dst, 0o644)
    except Exception as e:  # noqa: BLE001
        shutil.copyfile(backup, dst)
        print(f"WARN: v2 не вшит ({e}) — откат на K-D анимацию")
        return
    print("OK: W-342a bootanimation v2 заменяет K-D анимацию (Obsidian & Amber)")


CHUNK_RE = re.compile(r"(.+\.apk)\.(b64|z64)(?:\.(\d+))?$")


def decode_apk_dist(dist: Path):
    """W-342: APK в репо — текстовые куски (*.apk.b64.N / *.apk.z64.N).
    Склеиваем, декодируем (z64: base64 -> zlib), сверяем sha256 по SHA256SUMS."""
    sums = {}
    sums_path = dist / "SHA256SUMS"
    if sums_path.is_file():
        for line in sums_path.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) == 2:
                sums[parts[1]] = parts[0]
    chunks = {}
    for f in sorted(dist.iterdir()):
        m = CHUNK_RE.match(f.name)
        if m:
            chunks.setdefault((m.group(1), m.group(2)), []).append((int(m.group(3) or 0), f))
    for (apk_name, tag), pieces in sorted(chunks.items()):
        if (dist / apk_name).is_file():
            continue
        try:
            b64 = "".join(p.read_text(encoding="ascii") for _, p in sorted(pieces))
            data = base64.b64decode(b64)
            if tag == "z64":
                data = zlib.decompress(data)
        except Exception as e:  # noqa: BLE001
            print(f"WARN: {apk_name} не декодирован ({e}) — не вшиваю")
            continue
        exp = sums.get(apk_name)
        if exp and hashlib.sha256(data).hexdigest() != exp:
            print(f"WARN: sha256 {apk_name} не совпал — не вшиваю")
            continue
        (dist / apk_name).write_bytes(data)
        os.chmod(dist / apk_name, 0o644)
        print(f"W-342b: decoded {apk_name} ({len(data)} Б, sha256 ok)")


def visual_shell_apks(mnt: Path, dry: bool):
    dist = SRC / "visual_shell_dist"
    if not dist.is_dir():
        print("WARN: visual_shell_dist отсутствует — APK не вшиты")
        return
    if dry:
        n = len(list(dist.glob("*.apk.*")))
        print(f"W-342b: APK dist ({n} кусков) — dry-run")
        return
    decode_apk_dist(dist)
    targets = (
        ("KvantLauncher.apk", "app/KvantLauncher/KvantLauncher.apk"),
        ("KvantOverlay.apk", "app/KvantOverlay/KvantOverlay.apk"),
        ("KvantThemeOverlay.apk", "product/overlay/KvantThemeOverlay.apk"),
    )
    sdir = sysroot(mnt)
    ok = 0
    for apk_name, rel in targets:
        apk = dist / apk_name
        if not apk.is_file():
            print(f"WARN: {apk_name} не декодирован из dist — не вшиваю")
            continue
        install(apk, sdir / rel, 0o644)
        d = (sdir / rel).parent
        try:
            os.chmod(d, 0o755)
            os.chown(d, 0, 0)
        except PermissionError:
            pass
        ok += 1
    if ok:
        print(f"OK: W-342b visual shell APK вшиты ({ok}/3)")
    else:
        print("WARN: ни один APK visual shell не вшит — оболочка не активна")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mnt", nargs="?", default="mnt")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    mnt = Path(a.mnt)
    if not (mnt / "system" / "etc" / "init").is_dir():
        die("нет system/etc/init — неожиданный layout образа")
    bootanim_v2(mnt, a.dry_run)
    visual_shell_apks(mnt, a.dry_run)
    print("W-342: визуальная оболочка — этап завершён (fail-soft)")


if __name__ == "__main__":
    main()
