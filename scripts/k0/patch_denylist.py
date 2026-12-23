#!/usr/bin/env python3
"""W-335a K0/K-C/K-D: патч denylist + инжект слоя KVANT + брендинг KVANT OS.

1) Denylist: вставляет строку `disabled` ПЕРВОЙ строкой внутри блока
   `service <name> ...`. Опция `disabled` действует только внутри блока
   сервиса: добавление в конец файла или редефиниция в другом .rc не
   работают (см. разбор референса W-335).
2) K-C: если в репо есть scripts/kc (слой W-338a v3) — вшивает его:
   /system/kvant/{kvant-boot.sh,soul/*}, /system/bin/kquant-keeper,
   /system/etc/init/kvant_boot.rc. Выполняется внутри mount-сессии под sudo.
3) K-D (FULL_OS): брендинг KVANT OS (build.prop), debloat лишних приложений
   и bootanimation: сначала скачивается оригинал владельца по публичному
   ключу Диска (scripts/kc/bootanim_key.txt, md5 в bootanim_md5.txt),
   при недоступности — генерируется стилизованная анимация (gen_bootanimation).

Fail-closed: если ни один запрещённый сервис не найден (не FULL_OS), слой
не вшился или брендинг не записался — ошибка выхода 1. Секретов не
содержит (правило 0.4).

Использование: sudo python3 patch_denylist.py <mount> [--dry-run]
"""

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
        ["curl", "-sS", "--get", "--data-urlencode", "public_key=" + key,
         "https://cloud-api.yandex.net/v1/disk/public/resources/download"],
        capture_output=True, text=True,
    )
    if req.returncode != 0:
        print("K-D: cloud-api недоступен — fallback на генератор")
        return None
    try:
        href = json.loads(req.stdout)["href"]
    except (ValueError, KeyError):
        print("K-D: не разобрал ответ cloud-api — fallback на генератор")
        return None
    dl = subprocess.run(
        ["curl", "-L", "--fail", "--retry", "3", "--connect-timeout", "30",
         "-o", str(out), href],
        capture_output=True, text=True,
    )
    if dl.returncode != 0 or not out.is_file():
        print("K-D: скачать оригинальный bootanimation не удалось — fallback на генератор")
        return None
    md5_file = KC_DIR / "bootanim_md5.txt"
    if md5_file.is_file():
        expected = md5_file.read_text().strip().split()[0].lower()
        actual = hashlib.md5(out.read_bytes()).hexdigest()
        if actual != expected:
            print(f"FAIL: md5 bootanimation {actual} != {expected} — fail-closed")
            sys.exit(1)
        print(f"K-D: bootanimation скачан, md5 ok ({expected})")
    else:
        print("K-D: bootanimation скачан (md5-файла нет — пропускаю проверку)")
    return out


def apply_bootanimation(mount: Path, dry_run: bool):
    if dry_run:
        print("K-D: bootanimation — dry-run")
        return
    tmp = Path("/tmp") / "kvant_bootanimation.zip"
    src = try_download_bootanim(tmp)
    if src is None:
        sys.path.insert(0, str(KC_DIR))
        try:
            from gen_bootanimation import main as gen_main
            gen_main(tmp)
            src = tmp
        except SystemExit:
            raise
        except Exception as e:
            print(f"WARN: генератор bootanimation не сработал ({e}) — остаётся заводская анимация GSI")
            return
    from debloat_brand import install_bootanim
    install_bootanim(mount, str(src))


def _find_sysroot(mount: Path):
    """Находит корень system-раздела в образе (раскладки GSI бывают разные)."""
    for cand in (
        mount / "system" / "etc" / "build.prop",
        mount / "etc" / "build.prop",
        mount / "system" / "system" / "etc" / "build.prop",
        mount / "build.prop",
    ):
        if cand.is_file():
            return cand.parent.parent
    out = subprocess.run(
        ["find", str(mount), "-maxdepth", "5", "-name", "build.prop",
         "-not", "-path", "*/kvant/*"],
        capture_output=True, text=True,
    )
    hits = [p for p in out.stdout.split() if p]
    if len(hits) == 1:
        return Path(hits[0]).parent.parent
    print("FAIL: не нашёл build.prop в образе — неожиданная раскладка")
    for h in hits:
        print("  кандидат:", h)
    if not hits:
        print("  find ничего не вернул:", out.stdout.strip() or "(пусто)")
    sys.exit(1)


def apply_full_os_branding(mount: Path, dry_run: bool, build_tag: str):
    """K-D: брендинг KVANT OS + debloat + bootanimation (только FULL_OS)."""
    if dry_run:
        print("K-D: брендинг/debloat/bootanimation — dry-run, образ не меняется")
        return
    sysroot = _find_sysroot(mount)
    print(f"K-D: корень system: {sysroot}")
    if not (sysroot / "etc" / "init").is_dir():
        print(f"FAIL: нет {sysroot / 'etc' / 'init'} — неожиданный layout образа")
        sys.exit(1)
    build_prop = sysroot / "etc" / "build.prop"
    if not build_prop.is_file():
        print(f"FAIL: нет {build_prop} — брендинг не применить")
        sys.exit(1)

    sys.path.insert(0, str(KC_DIR))
    from debloat_brand import debloat, rewrite_build_prop
    rewrite_build_prop(build_prop, build_tag)
    debloat(mount)
    apply_bootanimation(mount, dry_run)
    print(f"OK: K-D брендинг KVANT OS применён ({build_tag})")


def main():
    ap = argparse.ArgumentParser(description="Denylist + инжект слоя KVANT + брендинг KVANT OS")
    ap.add_argument("mount", help="точка монтирования system-образа")
    ap.add_argument("--dry-run", action="store_true", help="показать, что будет изменено")
    args = ap.parse_args()

    if FULL_OS:
        print("FULL_OS: denylist НЕ применяется (полная сборка), слой KVANT вшивается")
    else:
        init_dir = Path(args.mount) / "system" / "etc" / "init"
        if not init_dir.is_dir():
            init_dir = Path(args.mount) / "etc" / "init"
        if not init_dir.is_dir():
            print(f"FAIL: нет {init_dir} — это system-образ GSI? Проверь монтирование.")
            sys.exit(1)

        report = {}
        for rc in sorted(init_dir.rglob("*.rc")):
            res = patch_file(rc, args.dry_run)
            if res:
                report[str(rc)] = res

        if not report:
            print("FAIL: ни один запрещённый сервис не найден — fail-closed")
            sys.exit(1)

        for path, names in sorted(report.items()):
            uniq = []
            for n in names:
                if n not in uniq:
                    uniq.append(n)
            print(f"patched {path}: {', '.join(uniq)}")
        print("OK: denylist применён" if not args.dry_run else "OK: dry-run завершён")

    # K-C: слой из scripts/kc (если есть) — тем же sudo-контекстом, той же mount-сессией
    inject_kvant_layer(Path(args.mount), args.dry_run)

    # K-D: FULL_OS — брендинг KVANT OS + debloat + bootanimation
    if FULL_OS:
        build_tag = f"r{os.environ.get('GITHUB_RUN_NUMBER', '7')}"
        apply_full_os_branding(Path(args.mount), args.dry_run, build_tag)


if __name__ == "__main__":
    main()
