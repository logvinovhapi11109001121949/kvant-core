#!/usr/bin/env python3
"""K-C: инжект несущего слоя KVANT OS (W-338a v3 + W-342 visual shell).

Использование: sudo python3 inject_kvant_layer.py <mnt>
  <mnt> — точка монтирования образа (внутри неё ожидается каталог system/).
Fail-closed: ошибки критической интеграции — exit 1; опциональные W-342
артефакты (bootanimation v2, APK) при отсутствии — WARN и продолжение.
Секретов не содержит (правило 0.4).
"""
import base64
import zlib
import glob
import hashlib
import os
import re
import shutil
import subprocess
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


def soft_install(src, dst, mode):
    """r12-паттерн: вшиваем только если источник существует, иначе WARN."""
    if not os.path.isfile(src):
        print(f"WARN: {src} отсутствует в репо — пропускаю (не критично)")
        return
    install(src, dst, mode)


if not os.path.isdir(os.path.join(MNT, "system", "etc", "init")):
    die("нет system/etc/init — неожиданный layout образа")

install(os.path.join(SRC, "kvant-boot-sys.sh"), os.path.join(MNT, "system/kvant/kvant-boot.sh"), 0o755)
install(os.path.join(SRC, "kquant-keeper"), os.path.join(MNT, "system/bin/kquant-keeper"), 0o755)
for f in ("VERSION", "autonomy.yaml", "kvant.prop"):
    install(os.path.join(SRC, "soul", f), os.path.join(MNT, "system/kvant/soul", f), 0o644)
install(os.path.join(SRC, "kvant_boot.rc"), os.path.join(MNT, "system/etc/init/kvant_boot.rc"), 0o644)
# r12: вшиваем FULL_OS.flag — GPU-гейт kvant-boot.sh v4 читает его на устройстве
if not os.path.isfile(os.path.join(SRC, "FULL_OS.flag")):
    die("нет scripts/kc/FULL_OS.flag — режим FULL_OS не согласован (см. w335_full_plan.md)")
install(os.path.join(SRC, "FULL_OS.flag"), os.path.join(MNT, "system/kvant/FULL_OS.flag"), 0o644)

soft_install(os.path.join(SRC, "voice_boot.sh"), os.path.join(MNT, "system/kvant/voice_boot.sh"), 0o755)
soft_install(os.path.join(SRC, "kvant_voice.rc"), os.path.join(MNT, "system/etc/init/kvant_voice.rc"), 0o644)

# --- W-342 (r14): фирменная анимация загрузки Obsidian & Amber -------------
# Генерация воспроизводима: Pillow+numpy, ZIP_STORED обязателен.
# При любой ошибке генерации — WARN (bootanimation не критичен для загрузки).
ba_src = os.path.join(SRC, "bootanim_v2", "gen_bootanimation_v2.py")
if os.path.isfile(ba_src):
    try:
        try:
            import PIL  # noqa: F401
        except Exception:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "--quiet", "--user", "Pillow"],
                check=True, timeout=300,
            )
        out = os.path.join(SRC, "bootanim_v2", "out")
        subprocess.run([sys.executable, ba_src, "--out", out], check=True, timeout=1800)
        install(
            os.path.join(out, "bootanimation.zip"),
            os.path.join(MNT, "system/media/bootanimation.zip"),
            0o644,
        )
    except Exception as e:  # noqa: BLE001
        print(f"WARN: bootanimation v2 не сгенерирован ({e}) — оставляю как есть")
else:
    print("WARN: scripts/kc/bootanim_v2 отсутствует — анимация не вшита")

# --- W-342: APK в репо хранятся как base64-куски (текстовый транспорт)
# (*.apk.b64.N / *.apk.z64.N) — склеиваем и декодируем с проверкой sha256.
# Формат z64: конкатенация кусков -> base64 -> zlib (компактнее и без монотонных кусков).
def decode_apk_dist(dist):
    sums = {}
    sums_path = os.path.join(dist, "SHA256SUMS")
    if os.path.isfile(sums_path):
        for line in open(sums_path, encoding="utf-8"):
            parts = line.split()
            if len(parts) == 2:
                sums[parts[1]] = parts[0]
    chunks = {}
    for pat, tag in ((r"(.+\.apk)\.b64(?:\.(\d+))?$", "b64"), (r"(.+\.apk)\.z64(?:\.(\d+))?$", "z64")):
        for f in glob.glob(os.path.join(dist, "*.apk.%s*" % tag)):
            m = re.match(pat, os.path.basename(f))
            if m:
                chunks.setdefault((m.group(1), tag), []).append((int(m.group(2) or 0), f))
    for (apk_name, tag), pieces in sorted(chunks.items()):
        apk = os.path.join(dist, apk_name)
        if os.path.isfile(apk):
            continue
        try:
            b64 = "".join(open(f, encoding="ascii").read() for _, f in sorted(pieces))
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
        with open(apk, "wb") as fh:
            fh.write(data)
        os.chmod(apk, 0o644)
        print(f"decoded {apk_name} ({len(data)} Б)")


DIST = os.path.join(SRC, "visual_shell_dist")
decode_apk_dist(DIST)
for apk, dst_rel in (
    ("KvantLauncher.apk", "system/app/KvantLauncher/KvantLauncher.apk"),
    ("KvantOverlay.apk", "system/app/KvantOverlay/KvantOverlay.apk"),
    ("KvantThemeOverlay.apk", "system/product/overlay/KvantThemeOverlay.apk"),
):
    soft_install(os.path.join(DIST, apk), os.path.join(MNT, dst_rel), 0o644)
    d = os.path.join(MNT, os.path.dirname(dst_rel))
    if os.path.isdir(d):
        os.chmod(d, 0o755)
        os.chown(d, 0, 0)

for c in (
    os.path.join(MNT, "system/kvant/kvant-boot.sh"),
    os.path.join(MNT, "system/bin/kquant-keeper"),
    os.path.join(MNT, "system/kvant/soul/autonomy.yaml"),
    os.path.join(MNT, "system/etc/init/kvant_boot.rc"),
    os.path.join(MNT, "system/kvant/FULL_OS.flag"),
):
    if not os.path.isfile(c):
        die(f"после инжекта не появился {c}")

print("OK: слой KVANT (K-C) вшит (+W-342 visual shell: fail-closed)")
