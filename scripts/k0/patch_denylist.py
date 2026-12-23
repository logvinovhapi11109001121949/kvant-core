#!/usr/bin/env python3
"""W-335a K0: корректное отключение сервисов Android в init-скриптах образа.

Вставляет строку `disabled` ПЕРВОЙ строкой внутри блока `service <name> ...`.
Опция `disabled` действует только внутри блока сервиса: добавление в конец файла
или редефиниция в другом .rc не работают (см. разбор референса W-335).

Fail-closed: если ни один запрещённый сервис не найден — ошибка выхода 1.

Использование: sudo python3 patch_denylist.py <mount> [--dry-run]
"""

import argparse
import re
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


def main():
    ap = argparse.ArgumentParser(description="Отключить запрещённые сервисы в .rc образа")
    ap.add_argument("mount", help="точка монтирования system-образа")
    ap.add_argument("--dry-run", action="store_true", help="показать, что будет изменено")
    args = ap.parse_args()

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


if __name__ == "__main__":
    main()
