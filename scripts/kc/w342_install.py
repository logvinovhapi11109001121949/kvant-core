#!/usr/bin/env python3
"""W-342 (r15): bootstrap для w342_install_impl.py (полная логика — .z64-куски).

Исходник impl хранится в репо как scripts/kc/w342_install_impl.py.z64.{0..N}
(zlib+base64, транспорт как у APK — см. W-342 dist). Декодируем, сверяем
sha256 (fail-closed), исполняем с сохранением argv (mnt / --dry-run).
pip-подтягивание Pillow+numpy выполняет сам impl (fail-soft, bootanim_v2).
Вызывается из scripts/k0/patch_denylist.py. Секретов нет (правило 0.4).
"""
import base64
import hashlib
import os
import runpy
import sys
import zlib
from pathlib import Path

SRC = Path(__file__).resolve().parent
IMPL_SHA256 = "925204a6d40a1c4de3c76fa4cb2d58685e7125da5dd3e80c0a1d83bb0361c9fd"


def main() -> None:
    pieces = sorted(
        SRC.glob("w342_install_impl.py.z64.*"),
        key=lambda p: int(p.name.rsplit(".", 1)[1]),
    )
    if not pieces:
        print("WARN: w342_install_impl.py.z64.* отсутствуют — visual shell не вшит")
        return
    try:
        b64 = "".join(p.read_text(encoding="ascii") for p in pieces)
        data = zlib.decompress(base64.b64decode(b64))
    except Exception as e:  # noqa: BLE001
        print(f"WARN: impl не декодирован ({e}) — visual shell не вшит")
        return
    if hashlib.sha256(data).hexdigest() != IMPL_SHA256:
        print("WARN: impl sha256 не совпал — visual shell не вшиваю (fail-closed)")
        return
    impl = SRC / "w342_install_impl.py"
    impl.write_bytes(data)
    os.chmod(impl, 0o644)
    runpy.run_path(str(impl), run_name="__main__")


if __name__ == "__main__":
    main()