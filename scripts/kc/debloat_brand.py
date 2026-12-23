#!/usr/bin/env python3
"""KVANT OS r7: брендинг, debloat и bootanimation для полной сборки (FULL_OS).

Вызывается из workflow внутри mount-сессии после patch_denylist.py:
  sudo python3 scripts/kc/debloat_brand.py <mnt> --bootanim work/bootanimation.zip \
      --build-tag r${GITHUB_RUN_NUMBER}

1) Брендинг (/system/etc/build.prop):
   ro.product.brand=KVANT, ro.product.manufacturer=Kvant Labs,
   ro.product.name=kvant_os, ro.product.model=KVANT OS,
   ro.build.display.id=KVANT OS, ro.lineage.version=KVANT OS 23.2 (<tag>).
2) Debloat: удаление лишних приложений из /system/app и /system/priv-app.
   Список намеренно короткий (ядро, лаунчер, Aperture-камера, Settings, Contacts,
   Dialer, Messages не трогаются). Отсутствующие пакеты — WARN, не ошибка.
3) Bootanimation: /system/media/bootanimation.zip <- KVANT (1440x3200, янтарное
   свечение на чёрном; если файл не передан — WARN, остаётся заводская GSI).

Fail-closed: нет build.prop, брендинг не записался, нет system/etc/init,
bootanim передан, но не вшился — exit 1. Секретов не содержит (правило 0.4).
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

BRANDING = {
    "ro.product.brand": "KVANT",
    "ro.product.manufacturer": "Kvant Labs",
    "ro.product.name": "kvant_os",
    "ro.product.model": "KVANT OS",
    "ro.build.display.id": "KVANT OS",
}

# Лишние приложения LineageOS-GSI: браузер, плеер, диктофон, ТВ, SIM-инструменты.
REMOVE_APPS = ["Jelly", "Eleven", "Recorder", "TV", "Stk", "Stk2"]


def die(msg):
    print(f"FAIL: {msg}")
    sys.exit(1)


def atomic_write(path, text):
    tmp = path.with_name(path.name + ".kvant_tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def rewrite_build_prop(path, build_tag):
    text = path.read_text(encoding="utf-8", errors="replace")
    keys_seen = set()
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if "=" in stripped and not stripped.startswith("#"):
            key = stripped.split("=", 1)[0].strip()
            if key in BRANDING:
                lines.append(f"{key}={BRANDING[key]}")
                keys_seen.add(key)
                continue
            if key == "ro.lineage.version":
                lines.append(f"ro.lineage.version=KVANT OS 23.2 ({build_tag})")
                keys_seen.add("__lineage_version")
                continue
        lines.append(line)

    additions = ["", "# --- KVANT OS (r7, FULL_OS) ---"]
    for key, value in BRANDING.items():
        if key not in keys_seen:
            additions.append(f"{key}={value}")
    if "__lineage_version" not in keys_seen:
        additions.append(f"ro.lineage.version=KVANT OS 23.2 ({build_tag})")

    new_text = "\n".join(lines + additions) + "\n"
    atomic_write(path, new_text)

    # fail-closed: перечитываем и проверяем результат
    check = path.read_text(encoding="utf-8", errors="replace")
    for key in ("ro.product.brand", "ro.product.model", "ro.build.display.id"):
        if f"{key}={BRANDING[key]}" not in check:
            die(f"брендинг не записался: нет строки {key}={BRANDING[key]}")
    if f"ro.lineage.version=KVANT OS 23.2 ({build_tag})" not in check:
        die("брендинг не записался: нет ro.lineage.version=KVANT OS")
    print(f"branding OK: build.prop -> KVANT OS ({build_tag})")


def debloat(mnt):
    removed, missing = [], []
    for root_name in ("app", "priv-app"):
        base = Path(mnt) / "system" / root_name
        if not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            if not entry.is_dir():
                continue
            for name in REMOVE_APPS:
                if entry.name == name or entry.name.startswith(name + "_"):
                    shutil.rmtree(entry, ignore_errors=False)
                    removed.append(str(entry))
                    break
    for entry in removed:
        if Path(entry).exists():
            die(f"debloat: {entry} не удалился")
    for name in REMOVE_APPS:
        if not any(name in r for r in removed):
            missing.append(name)
    for r in removed:
        print(f"debloat: removed {r}")
    if missing:
        print(f"WARN: в образе не нашлись (не удалялись): {', '.join(missing)}")
    print(f"OK: debloat завершён (удалено {len(removed)})")


def install_bootanim(mnt, path):
    if not path:
        print("WARN: bootanimation не передан — остаётся заводская GSI")
        return
    src = Path(path)
    if not src.is_file():
        print(f"WARN: bootanimation не найден ({path}) — остаётся заводская GSI")
        return
    media = Path(mnt) / "system" / "media"
    media.mkdir(parents=True, exist_ok=True)
    dst = media / "bootanimation.zip"
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o644)
    os.chown(dst, 0, 0)
    if not dst.is_file() or dst.stat().st_size == 0:
        die("bootanimation не вшился")
    print(f"installed {dst} ({dst.stat().st_size} байт)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mnt")
    ap.add_argument("--bootanim", default="")
    ap.add_argument("--build-tag", default=os.environ.get("KVANT_BUILD_TAG", "r7"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    mnt = Path(args.mnt)
    build_prop = mnt / "system" / "etc" / "build.prop"
    if not (mnt / "system" / "etc" / "init").is_dir():
        die("нет system/etc/init — неожиданный layout образа")
    if not build_prop.is_file():
        die("нет system/etc/build.prop — брендинг не применить")

    if args.dry_run:
        print("DRY-RUN: брендинг/debloat/bootanimation не применяются")
        return

    rewrite_build_prop(build_prop, args.build_tag)
    debloat(mnt)
    install_bootanim(mnt, args.bootanim)
    print("OK: KVANT OS брендинг + debloat + bootanimation вшиты")


if __name__ == "__main__":
    main()
