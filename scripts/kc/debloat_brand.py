#!/usr/bin/env python3
"""K-D: брендинг KVANT OS + debloat лишних приложений + установка bootanimation.

Вызывается из patch_denylist.py внутри mount-сессии (sudo) в FULL_OS-сборках.
Fail-closed: нет build.prop / init-каталога, брендинг не записался,
bootanimation не вшился — ошибка выхода 1. Секретов не содержит (правило 0.4).

Использование: sudo python3 debloat_brand.py <mnt> [--build-tag r10] [--dry-run]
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
    # r10: identity через system-квалифицированные props. init резолвит
    # ro.product.* по ro.product.property_source_order (дефолт
    # product,odm,vendor,system_ext,system) — HyperOS-vendor перебивал KVANT
    # при DSU. Источник "system" читает именно ro.product.system.*.
    "ro.product.system.brand": "KVANT",
    "ro.product.system.manufacturer": "Kvant Labs",
    "ro.product.system.name": "kvant_os",
    "ro.product.system.model": "KVANT OS",
    "ro.product.property_source_order": "system",
}
REMOVE_APPS = ["Jelly", "Eleven", "Recorder", "TV", "Stk", "Stk2"]


def die(msg):
    print(f"FAIL: {msg}")
    sys.exit(1)


def _sysroot(mnt: Path):
    """Корень system в образе: у большинства GSI это <mnt>/system, но бывает <mnt>."""
    return mnt / "system" if (mnt / "system").is_dir() else mnt


def atomic_write(path: Path, text: str):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    try:
        os.chown(tmp, 0, 0)
    except PermissionError:
        print("WARN: chown не удался (нет root) — владелец не сменён")
    os.replace(tmp, path)
    if not path.is_file() or not path.read_text(encoding="utf-8", errors="replace"):
        die(f"после записи не прочитался {path}")


def rewrite_build_prop(path: Path, build_tag: str):
    """Заменяет значения брендинга и версию сборки; отсутствующие — дописывает."""
    text = path.read_text(encoding="utf-8", errors="replace")
    out, seen = [], set()
    for line in text.splitlines():
        key = None
        if line.strip() and not line.strip().startswith("#") and "=" in line:
            key = line.split("=", 1)[0].strip()
        if key in BRANDING:
            out.append(f"{key}={BRANDING[key]}")
            seen.add(key)
        elif key == "ro.lineage.version":
            out.append(f"ro.lineage.version=KVANT OS 23.2 ({build_tag})")
            seen.add(key)
        else:
            out.append(line)
    if "ro.lineage.version" not in seen:
        out.append(f"ro.lineage.version=KVANT OS 23.2 ({build_tag})")
    missing = [k for k in BRANDING if k not in seen]
    if missing:
        out.append(f"# --- KVANT OS ({build_tag}) ---")
        for k in missing:
            out.append(f"{k}={BRANDING[k]}")
    atomic_write(path, "\n".join(out) + "\n")

    check = path.read_text(encoding="utf-8", errors="replace")
    for k in list(BRANDING) + ["ro.lineage.version"]:
        if f"{k}=" not in check:
            die(f"после записи в build.prop не найден {k}")
    print(f"OK: build.prop переписан ({build_tag})")


def debloat(mnt: Path):
    """Вырезает приложения из /system/app и /system/priv-app (fail-closed на исчезновение)."""
    sysroot = _sysroot(mnt)
    removed = []
    for base_name in ("app", "priv-app"):
        base = sysroot / base_name
        if not base.is_dir():
            continue
        for name in REMOVE_APPS:
            for d in sorted(base.iterdir()):
                if d.name == name or d.name.startswith(name + "_"):
                    if d.exists():
                        shutil.rmtree(d)
                        removed.append(str(d))
    warned = [n for n in REMOVE_APPS if n not in {Path(r).name.rsplit("_", 1)[0] for r in removed}]
    if warned:
        print("WARN: в образе не нашлись: " + ", ".join(sorted(set(warned))))
    for name in REMOVE_APPS:
        for base_name in ("app", "priv-app"):
            base = sysroot / base_name
            if not base.is_dir():
                continue
            for d in base.iterdir():
                if (d.name == name or d.name.startswith(name + "_")) and d.exists():
                    die(f"не удалось удалить {d}")
    print(f"OK: debloat выполнен, удалено: {len(removed)} каталогов")


def install_bootanim(mnt: Path, src_path: str):
    """Устанавливает bootanimation.zip в system/media (0644, root:root)."""
    sysroot = _sysroot(mnt)
    if not src_path or not Path(src_path).is_file():
        print("WARN: bootanimation не найден — остаётся заводская анимация GSI")
        return
    media = sysroot / "media"
    media.mkdir(parents=True, exist_ok=True)
    dst = media / "bootanimation.zip"
    ours_anim = dst
    shutil.copyfile(src_path, dst)
    os.chmod(dst, 0o644)
    try:
        os.chown(dst, 0, 0)
    except PermissionError:
        print("WARN: chown не удался (нет root) — владелец не сменён")
    if not dst.is_file() or dst.stat().st_size == 0:
        die(f"bootanimation не вшился: {dst}")
    print(f"OK: bootanimation установлен: {dst} ({dst.stat().st_size} байт)")
    # r10: BootAnimation ищет файл по порядку PRODUCT_BOOTANIMATION_FILE
    # (/product/media) РАНЬШЕ system/media — заводская GSI-анимация перебивала
    # нашу. Заменяем симлинком на нашу. Владелец симлинка меняем lchown'ом:
    # chown следовал бы по цели "/system/..." на хосте раннера (ENОENT, инцидент
    # run #10).
    prod_media = sysroot / "product" / "media" / "bootanimation.zip"
    if ours_anim.is_file() and prod_media.exists() and not prod_media.is_symlink():
        prod_media.unlink()
        os.symlink("/system/media/bootanimation.zip", str(prod_media))
        try:
            os.lchown(prod_media, 0, 0)
        except PermissionError:
            print("WARN: lchown не удался (нет root) — владелец симлинка не сменён")
        print("OK: /product/media/bootanimation.zip -> симлинк на нашу анимацию")
    elif prod_media.is_symlink():
        print("OK: /product/media/bootanimation.zip уже симлинк")


def main():
    ap = argparse.ArgumentParser(description="Брендинг KVANT OS + debloat + bootanimation")
    ap.add_argument("mnt", help="точка монтирования system-образа")
    ap.add_argument("--bootanim", default="", help="путь к bootanimation.zip (опционально)")
    ap.add_argument("--build-tag", default=os.environ.get("KVANT_BUILD_TAG", "r7"))
    ap.add_argument("--dry-run", action="store_true", help="показать, что будет изменено")
    args = ap.parse_args()

    sysroot = _sysroot(Path(args.mnt))
    if not (sysroot / "etc" / "init").is_dir():
        die(f"нет {sysroot / 'etc' / 'init'} — это system-образ GSI?")
    build_prop = sysroot / "etc" / "build.prop"
    if not build_prop.is_file():
        die(f"нет {build_prop}")
    if args.dry_run:
        print("K-D: dry-run — ничего не изменено")
        return
    rewrite_build_prop(build_prop, args.build_tag)
    debloat(Path(args.mnt))
    install_bootanim(Path(args.mnt), args.bootanim)


if __name__ == "__main__":
    main()
