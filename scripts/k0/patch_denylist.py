#!/usr/bin/env python3
"""W-335a K0/K-C: патч denylist + инжект несущего слоя KVANT в system-образ.

Режимы (выбираются наличием файла scripts/kc/FULL_OS.flag):
  СПАЙК (по умолчанию): denylist применяется — zygote/surfaceflinger/system_server
      получают `disabled`, GSI грузится без system_server (headless K0/K-C).
  FULL_OS: denylist НЕ применяется — система грузится целиком (Android UI),
      слой KVANT вшивается и стартует рядом (семантика W-338a на GSI 23.2).

1) Denylist (только спайк): вставляет строку `disabled` ПЕРВОЙ строкой внутри
   блока `service <name> ...`. Опция `disabled` действует только внутри блока
   сервиса: добавление в конец файла или редефиниция в другом .rc не
   работают (см. разбор референса W-335).
2) K-C: если в репо есть scripts/kc (слой W-338a v3) — вшивает его:
   /system/kvant/{kvant-boot.sh,soul/*}, /system/bin/kquant-keeper,
   /system/etc/init/kvant_boot.rc. Выполняется внутри mount-сессии под sudo.

Fail-closed: в спайке, если ни один запрещённый сервис не найден или слой
не вшился — ошибка выхода 1. В FULL_OS проверка denylist не применяется,
но вшивание слоя остаётся fail-closed. Секретов не содержит (правило 0.4).

Использование: sudo python3 patch_denylist.py <mount> [--dry-run]
"""

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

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
    """K-C: вшить слой KVANT (W-338a v3) из scripts/kc, если он есть в репо.

    Возвращает True, если слой вшит/готов к вшиванию, False — если в репо нет
    scripts/kc (тогда это чистый K0-спайк). Fail-closed при ошибках установки.
    """
    src = Path(__file__).resolve().parent.parent / "kc"
    boot = src / "kvant-boot-sys.sh"
    keeper = src / "kquant-keeper"
    soul = src / "soul"
    rc = src / "kvant_boot.rc"
    need = [boot, keeper, rc, soul / "autonomy.yaml", soul / "VERSION", soul / "kvant.prop"]
    missing = [str(p) for p in need if not p.is_file()]
    if missing:
        if dry_run:
            print(f"K-C: слой в репо неполный, пропускаю (нет: {', '.join(missing)})")
        return False

    if dry_run:
        print("K-C: слой готов к вшиванию (dry-run образ не меняет)")
        return True

    sysdir = mount / "system"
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


def main():
    ap = argparse.ArgumentParser(description="Denylist + инжект слоя KVANT в .rc/.img")
    ap.add_argument("mount", help="точка монтирования system-образа")
    ap.add_argument("--dry-run", action="store_true", help="показать, что будет изменено")
    args = ap.parse_args()

    full_os = (Path(__file__).resolve().parent.parent / "kc" / "FULL_OS.flag").is_file()

    if full_os:
        print("FULL_OS: denylist НЕ применяется — полная загрузка Android, слой KVANT стартует рядом")
    else:
        root = Path(args.mount) / "system" / "etc" / "init"
        if not root.is_dir():
            print(f"FAIL: нет {root} — это system-образ GSI? Проверь монтирование.")
            sys.exit(1)

        report = {}
        for rc in sorted(root.rglob("*.rc")):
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


if __name__ == "__main__":
    main()
