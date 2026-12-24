#!/usr/bin/env python3
"""K-C: инжект несущего слоя KVANT OS (W-338a v3) в примонтированный system-GSI.

Использование: sudo python3 inject_kvant_layer.py <mnt>
  <mnt> — точка монтирования образа (внутри неё ожидается каталог system/).
Fail-closed: любая ошибка — exit 1. Секретов не содержит (правило 0.4).
"""
import os
import shutil
import sys

MNT = sys.argv[1] if len(sys.argv) > 1 else "mnt"
SRC = os.path.dirname(os.path.abspath(__file__))


def die(msg):
    print(f"FAIL: {msg}")
    sys.exit(1)


def install(src, dst, mode):
    d = os.path.dirname(dst)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    shutil.copyfile(src, dst)
    os.chmod(dst, mode)
    os.chown(dst, 0, 0)
    print(f"installed {dst} ({oct(mode)})")


if not os.path.isdir(os.path.join(MNT, "system", "etc", "init")):
    die("нет system/etc/init — неожиданный layout образа")

install(os.path.join(SRC, "kvant-boot-sys.sh"), os.path.join(MNT, "system/kvant/kvant-boot.sh"), 0o755)
install(os.path.join(SRC, "kquant-keeper"), os.path.join(MNT, "system/bin/kquant-keeper"), 0o755)
for f in ("VERSION", "autonomy.yaml", "kvant.prop"):
    install(os.path.join(SRC, "soul", f), os.path.join(MNT, "system/kvant/soul", f), 0o644)
install(os.path.join(SRC, "kvant_boot.rc"), os.path.join(MNT, "system/etc/init/kvant_boot.rc"), 0o644)

# r12 (W-340): голосовой контур + флаг FULL_OS (мягкая установка).
def soft_install(src, dst, mode, label):
    if os.path.isfile(src):
        install(src, dst, mode)
    else:
        print(f"WARN: {label} нет в репо — {os.path.basename(dst)} не вшивается")

soft_install(os.path.join(SRC, "kvant_voice.rc"),
             os.path.join(MNT, "system/etc/init/kvant_voice.rc"), 0o644, "kvant_voice.rc")
soft_install(os.path.join(SRC, "voice_boot.sh"),
             os.path.join(MNT, "system/kvant/voice_boot.sh"), 0o755, "voice_boot.sh")
soft_install(os.path.join(SRC, "FULL_OS.flag"),
             os.path.join(MNT, "system/kvant/FULL_OS.flag"), 0o644, "FULL_OS.flag")

for c in (
    os.path.join(MNT, "system/kvant/kvant-boot.sh"),
    os.path.join(MNT, "system/bin/kquant-keeper"),
    os.path.join(MNT, "system/kvant/soul/autonomy.yaml"),
    os.path.join(MNT, "system/etc/init/kvant_boot.rc"),
):
    if not os.path.isfile(c):
        die(f"после инжекта не появился {c}")

print("OK: слой KVANT (K-C) вшит")
