#!/usr/bin/env python3
"""W-335 r16: bootstrap для patch_denylist_impl.py (полная логика — .z64-куски).

Транспорт как у APK dist (zlib+base64, куски <=1200 символов — длинные аргументы
MCP-пуша не репрезентируемы; см. W-342). Декодируем, сверяем sha256 (fail-closed),
исполняем с сохранением argv (mnt / --dry-run). __file__ остаётся
scripts/k0/patch_denylist.py: impl лежит рядом, поэтому Path(__file__).resolve()
.parent / "kc" внутри impl указывает на scripts/kc — как у исходника. Секретов
нет (правило 0.4). Запуск: sudo python3 scripts/k0/patch_denylist.py mnt [--dry-run]
"""
import base64
import hashlib
import os
import runpy
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMPL_SHA256 = "581a99b2a1c16ba754a3877a078d21cf04866193a446eff6d54627e483bfd9aa"


def main() -> None:
    pieces = sorted(
        HERE.glob("patch_denylist_impl.py.z64.*"),
        key=lambda p: int(p.name.rsplit(".", 1)[1]),
    )
    if not pieces:
        print("FAIL: patch_denylist_impl.py.z64.* отсутствуют — сборка остановлена")
        sys.exit(1)
    try:
        b64 = "".join(p.read_text(encoding="ascii") for p in pieces)
        data = zlib.decompress(base64.b64decode(b64))
    except Exception as e:  # noqa: BLE001
        print(f"FAIL: impl не декодирован ({e}) — fail-closed")
        sys.exit(1)
    if hashlib.sha256(data).hexdigest() != IMPL_SHA256:
        print("FAIL: impl sha256 не совпал — fail-closed")
        sys.exit(1)
    impl = HERE / "patch_denylist_impl.py"
    impl.write_bytes(data)
    os.chmod(impl, 0o644)
    runpy.run_path(str(impl), run_name="__main__")


if __name__ == "__main__":
    main()
