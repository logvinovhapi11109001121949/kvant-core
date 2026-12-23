#!/data/data/com.termux/files/usr/bin/bash
# ============================================================
# KVANT W-335a · K0 DSU-spike — сборка прямо на устройстве
# (Xiaomi 15 Ultra, Termux + root/KSU; совместим с запуском
#  из self-hosted runner внутри proot-distro Ubuntu)
#
# Использование:
#   bash build_on_device.sh <путь-к-базе.img|.7z|.zip> [md5-базы]
#
# Что делает:
#   1. нормализация базы (sparse/raw/7z/zip -> raw ext4)
#   2. denylist-патч: zygote/system_server/surfaceflinger -> disabled
#      ВНУТРИ блока сервиса (корректный способ)
#   3. инжект зонда /system/kvant/spike.sh + kvant_spike.rc (class core)
#   4. e2fsck -> img2simg -> gzip для DSU
#
# Результат:
#   $KVANT_BUILD/KVANT-GSI-W335-spike.img   (sparse)
#   $KVANT_BUILD/KVANT-GSI-W335-spike.gz    (для DSU Loader)
#
# Требования: Termux-пакеты: python gzip e2fsprogs simg2img p7zip
#             root (su) — только для патча/инжекта (единый su-вызов,
#             чтобы mount-namespace не разъехались между вызовами)
#
# Правила: fail-closed (любая ошибка = выход 1), без секретов (0.4),
#          install_304/305 не трогаются (0.7), SB-151 (наружу ничего).
# ============================================================

set -uo pipefail

BASE="${1:-}"
BASE_MD5="${2:-}"
KVANT_BUILD="${KVANT_BUILD:-$HOME/kvant-build}"

fail() { echo "FAIL: $*" >&2; exit 1; }
log()  { echo "== $*"; }

# --- инструменты: Termux-префикс в приоритете (bionic-бинари видны и под su)
TB="/data/data/com.termux/files/usr/bin"
resolve() {
    if [ -x "$TB/$1" ]; then echo "$TB/$1"
    elif command -v "$1" >/dev/null 2>&1; then command -v "$1"
    else return 1
    fi
}

PYBIN=""
if   [ -x "$TB/python" ];  then PYBIN="$TB/python"
elif [ -x "$TB/python3" ]; then PYBIN="$TB/python3"
elif command -v python  >/dev/null 2>&1; then PYBIN="$(command -v python)"
elif command -v python3 >/dev/null 2>&1; then PYBIN="$(command -v python3)"
else fail "нет python: pkg install python"
fi
PYBIN_ABS="$(readlink -f "$PYBIN" 2>/dev/null || echo "$PYBIN")"

for t in md5sum gzip e2fsck img2simg simg2img; do
    resolve "$t" >/dev/null || fail "нет инструмента $t (pkg install $t)"
done
MD5BIN="$(resolve md5sum)"
GZIPBIN="$(resolve gzip)"
E2FSCKBIN="$(resolve e2fsck)"
IMG2SIMGBIN="$(resolve img2simg)"
SIMG2IMGBIN="$(resolve simg2img)"

SU="/system/bin/su"
[ -x "$SU" ] || SU="$(command -v su || true)"
[ -n "$SU" ] || fail "нет su: нужен KernelSU/Magisk"

# --- root-гейт -------------------------------------------------------------
log "проверка root (su)"
SU_ID="$("$SU" -c "id -u" 2>/dev/null || echo X)"
[ "$SU_ID" = "0" ] || fail "su не дал root (вышло '$SU_ID'). Нужен KernelSU/Magisk и разрешение для Termux."
log "root: OK"

[ -n "$BASE" ] || fail "нет аргумента: путь к базовому образу (.img/.7z/.zip)"
[ -f "$BASE" ] || fail "файл не найден: $BASE"

# --- рабочая папка ---------------------------------------------------------
rm -rf "$KVANT_BUILD"
mkdir -p "$KVANT_BUILD" || fail "не создать $KVANT_BUILD"
cd "$KVANT_BUILD" || fail "не войти в $KVANT_BUILD"

# --- база + md5 ------------------------------------------------------------
cp -f "$BASE" base.bin || fail "не скопировать базу"
log "база: $(du -h base.bin | awk '{print $1}')"

if [ -n "$BASE_MD5" ]; then
    EXPECTED="$(printf '%s' "$BASE_MD5" | tr -d '[:space:]' | tr 'A-Z' 'a-z')"
    ACTUAL="$("$MD5BIN" base.bin | awk '{print $1}')"
    echo "md5 expected=$EXPECTED actual=$ACTUAL"
    [ "$EXPECTED" = "$ACTUAL" ] || fail "MD5 MISMATCH — fail-closed"
    log "md5: OK"
fi

# --- нормализация ----------------------------------------------------------
MAGIC="$("$PYBIN" -c "print(open('base.bin','rb').read(4).hex())")"
log "magic=$MAGIC"
case "$MAGIC" in
    377abcaf*) 7z x base.bin -obase_dir >/dev/null 2>&1
               INNER="$(find base_dir -type f -name '*.img' | head -1)"
               [ -n "$INNER" ] || fail ".img внутри 7z не найден"
               cp -f "$INNER" base.img ;;
    504b0304*) unzip -o -q base.bin -d base_dir
               INNER="$(find base_dir -type f -name '*.img' | head -1)"
               [ -n "$INNER" ] || fail ".img внутри zip не найден"
               cp -f "$INNER" base.img ;;
    3aff26ed*) "$SIMG2IMGBIN" base.bin base.img ;;
    *)         cp -f base.bin base.img ;;
esac
[ -f base.img ] || fail "не получить raw-образ"
log "raw: $(du -h base.img | awk '{print $1}')"

# EROFS fail-closed
"$PYBIN" - "$PWD" <<'PYEOF'
import sys
with open(sys.argv[1] + "/base.img", "rb") as f:
    f.seek(1024)
    sb = f.read(4)
if sb == b"\xe2\xe1\xf5\xe0":
    print("FAIL: база EROFS — для K0 нужен ext4")
    sys.exit(1)
print("fs: ok (не EROFS)")
PYEOF
[ $? -eq 0 ] || fail "проверка ФС не пройдена"

# --- патчер (встроенный, тот же алгоритм, что в репо) -----------------------
cat > patch_denylist.py <<'PYEOF'
#!/usr/bin/env python3
"""W-335a K0: отключение сервисов вставкой `disabled` ВНУТРИ блока сервиса."""
import re, sys
from pathlib import Path

DENY_SUBSTR = ("zygote", "surfaceflinger", "system_server")
SERVICE_RE = re.compile(r"^service\s+(\S+)")
INDENT_RE = re.compile(r"^[ \t]")

def find_block_end(lines, start):
    i = start + 1
    while i < len(lines):
        s = lines[i].strip()
        if s and not INDENT_RE.match(lines[i]):
            return i - 1
        i += 1
    return len(lines) - 1

def patch_file(path, dry=False):
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    out, patched, i = [], [], 0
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
                    patched.append(name + " (already)")
        i += 1
    if patched and not dry:
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return patched

def main():
    dry = "--dry-run" in sys.argv
    mount = [a for a in sys.argv[1:] if not a.startswith("--")][0]
    root = Path(mount) / "system" / "etc" / "init"
    if not root.is_dir():
        print(f"FAIL: нет {root}"); sys.exit(1)
    report = {}
    for rc in sorted(root.rglob("*.rc")):
        res = patch_file(rc, dry)
        if res: report[str(rc)] = res
    if not report:
        print("FAIL: ни один запрещённый сервис не найден"); sys.exit(1)
    for p, names in sorted(report.items()):
        print(f"patched {p}: {', '.join(dict.fromkeys(names))}")
    print("OK: denylist применён" if not dry else "OK: dry-run")

if __name__ == "__main__":
    main()
PYEOF

# --- зонд и rc (встроенные) -------------------------------------------------
cat > spike.sh <<'SHEOF'
#!/system/bin/sh
OUT=/data/local/tmp/kvant_spike.log
{
    echo "KVANT_SPIKE $(date -u +%FT%TZ)"
    echo "uptime_s=$(cut -d' ' -f1 /proc/uptime)"
    echo "selinux_enforce=$(cat /sys/fs/selinux/enforce 2>/dev/null || echo unknown)"
    grep MemAvailable /proc/meminfo 2>/dev/null || true
    grep MemTotal /proc/meminfo 2>/dev/null || true
    echo '--- live native services (HAL)'
    (ps -A -o NAME 2>/dev/null || ps -A) | grep -Ei \
        'cameraserver|camera\.provider|wpa_supplicant|netd|vold|adbd|logd|servicemanager|hwservicemanager|ueventd|surfaceflinger|zygote' || true
    echo '--- devices'
    ls /dev/dri 2>/dev/null || echo 'no /dev/dri'
    ls /dev/kgsl* 2>/dev/null || echo 'no /dev/kgsl'
    echo '--- vulkan ICD files'
    ls /vendor/lib64/hw/vulkan.*.so 2>/dev/null || echo 'no vulkan ICD in /vendor/lib64/hw'
    echo '--- camera provider files'
    ls /vendor/lib64/hw/camera.*.so 2>/dev/null || echo 'no camera HAL in /vendor/lib64/hw'
    echo '--- DE-write test (/data/kvant)'
    if mkdir -p /data/kvant/logs 2>/dev/null \
        && echo "de_write_test=$(date +%s)" > /data/kvant/logs/de_write_test 2>/dev/null; then
        echo 'DE write OK'
    else
        echo 'DE write FAIL'
    fi
    echo 'KVANT_SPIKE_END'
} > "$OUT" 2>&1
cat "$OUT"
log -t KVANT_SPIKE "probe finished, log at $OUT"
SHEOF

cat > kvant_spike.rc <<'RCEOF'
service kvant_spike /system/bin/sh /system/kvant/spike.sh
    class core
    user root
    oneshot
RCEOF

# --- корневой проход: монтирование + патч + инжект + umount ОДНИМ su-вызовом
cat > root_stage.sh <<'RSEOF'
#!/system/bin/sh
WORK="$1"; PY="$2"
MNT="$WORK/mnt"
err() { echo "ROOT-STAGE FAIL: $*" >&2; exit 1; }
mkdir -p "$MNT" || err "не создать mnt"
mount -o loop "$WORK/base.img" "$MNT" || err "loop-mount не сработал"
"$PY" "$WORK/patch_denylist.py" "$MNT" --dry-run || err "dry-run denylist"
"$PY" "$WORK/patch_denylist.py" "$MNT" || err "denylist не применился"
mkdir -p "$MNT/system/kvant" || err "не создать system/kvant"
cp "$WORK/spike.sh" "$MNT/system/kvant/spike.sh" || err "cp spike.sh"
chmod 0755 "$MNT/system/kvant/spike.sh"
cp "$WORK/kvant_spike.rc" "$MNT/system/etc/init/kvant_spike.rc" || err "cp rc"
chmod 0644 "$MNT/system/etc/init/kvant_spike.rc"
ls -la "$MNT/system/kvant"
umount "$MNT" || err "umount не сработал"
echo "ROOT-STAGE OK"
RSEOF

log "корневой проход (одним su-вызовом)"
"$SU" -c "sh $PWD/root_stage.sh $PWD $PYBIN_ABS" || fail "корневой проход не прошёл"

# --- e2fsck -----------------------------------------------------------------
log "e2fsck"
"$E2FSCKBIN" -fy base.img || fail "e2fsck вернул ошибку"

# --- repack -----------------------------------------------------------------
log "img2simg"
"$IMG2SIMGBIN" base.img KVANT-GSI-W335-spike.img || fail "img2simg не сработал"
"$MD5BIN" KVANT-GSI-W335-spike.img | tee KVANT-GSI-W335-spike.img.sha256

log "gzip для DSU (несколько минут на 3 ГБ)"
"$GZIPBIN" -c base.img > KVANT-GSI-W335-spike.gz || fail "gzip не сработал"
"$MD5BIN" KVANT-GSI-W335-spike.gz | tee KVANT-GSI-W335-spike.gz.sha256

log "ИТОГ:"
ls -lh KVANT-GSI-W335-spike.img KVANT-GSI-W335-spike.gz

cat <<'NEXT'
------------------------------------------------------------
ДАЛЬШЕ (DSU):
1. Раздать .gz по HTTP только на localhost (SB-151):
     python -m http.server 8088 --bind 127.0.0.1   (в этой папке)
   URL для DSU Loader: http://127.0.0.1:8088/KVANT-GSI-W335-spike.gz
   (если DSU Loader не берёт localhost — выложить .gz на Диск, временная ссылка)
2. Настройки → Для разработчиков → DSU Loader → вставить URL → перезагрузка.
3. Проверки — по docs/w335a_dsu_checklist.md (ADB с ПК).
4. Откат: перезагрузка.
------------------------------------------------------------
NEXT
