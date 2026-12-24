#!/system/bin/sh
# K-C (W-335): загрузчик несущего слоя KVANT OS, ВШИТЫЙ в образ (не KSU-overlay).
# r12: монтирование псевдо-ФС в chroot (proc/sysfs/dev/dev/pts/dev/shm), синхронизация
# PID-файлов со сторожем (kquant-keeper), монотонное время лок-гейта (uptime вместо
# RTC), ожидание sys.boot_completed при FULL_OS.flag, LD_LIBRARY_PATH вендорских
# ускорителей. Отличие от W-338a v3: wait /data вместо sys.boot_completed —
# без system_server boot_completed не выставляется (w335_full_plan.md).
# Секретов не содержит (правило 0.4).
#
# Схема подъёма (v4, как в W-338a):
#   - llama-server: Android-сайд (bionic PIE-лоадер), run-скрипт через `sh run`, порт 11435;
#   - brain: chroot rootfs (python3.12 в /opt/python312), порт 8080;
#   - сеть общая: brain в chroot видит 127.0.0.1:11435;
#   - runit в rootfs нет — boot_orchestra up в chroot НЕ используется.
KVANT_BASE_DIR="${KVANT_BASE_DIR:-/data/kvant}"
ROOTFS="${ROOTFS:-$KVANT_BASE_DIR/rootfs}"
LOGDIR="${LOGDIR:-$KVANT_BASE_DIR/logs}"
LOG="${LOG:-$LOGDIR/system_boot.log}"
# r10: зеркало лога в /metadata — переживает перезагрузку и не зашифровано FBE,
# поэтому читается и после возврата в HyperOS (офлайн-верификация DSU).
META_LOGDIR="/metadata/kvant/logs"
META_LOG="${META_LOG:-$META_LOGDIR/system_boot.log}"
mkdir -p "$META_LOGDIR" 2>/dev/null || true
SOUL_DIR="${SOUL_DIR:-/system/kvant/soul}"
KEEPER="${KEEPER:-/system/bin/kquant-keeper}"
LLAMA_RUN="${LLAMA_RUN:-$KVANT_BASE_DIR/deployment/termux/llama-server/run}"
LLAMA_PORT="${KVANT_LLM_PORT:-11435}"
BRAIN_PORT="${KVANT_SERVICE_BRAIN_PORT:-8080}"
STAGE_WAIT=${KVANT_BOOT_STAGE_WAIT:-90}
DATA_WAIT=${KVANT_BOOT_DATA_WAIT:-180}

log(){
    m="$*"
    ts="[$(date '+%F %T')]"
    echo "$ts $m" >> "$LOG" 2>/dev/null || echo "kvant-boot: $m" > /dev/kmsg 2>/dev/null
    echo "$ts $m" >> "$META_LOG" 2>/dev/null
}
# r10: маркер старта пишем сразу, до ожидания /data — по нему видно,
# что init вообще поднял kvant_boot (в DSU userdata мы его не увидим офлайн).
log "kvant-boot: сервис стартовал (uptime=$(cut -d ' ' -f1 /proc/uptime 2>/dev/null))"

# r12: монотонное время ядра в целых секундах (RTC на ранней загрузке может
# скакать от 1970 до NTP — lock-гейт и wait-таймеры работают только по uptime).
upsec(){
    cut -d. -f1 /proc/uptime 2>/dev/null || echo 0
}

# --- этап 1: ждём /data (late_start/wait /data) ---
i=0
while :; do
    if mkdir -p /data/kvant 2>/dev/null && : > /data/kvant/.boot_probe 2>/dev/null; then
        rm -f /data/kvant/.boot_probe
        break
    fi
    sleep 3; i=$((i+3))
    [ $i -ge $DATA_WAIT ] && { log "!! /data не готов за ${DATA_WAIT}s — выходим"; exit 1; }
done
sleep 5
mkdir -p "$LOGDIR" "$KVANT_BASE_DIR/state" 2>/dev/null || true
log "=== kvant-boot (K-C, вшитый) старт ==="

# --- этап 2: soul read-only ---
if [ -d "$SOUL_DIR" ] && [ -f "$SOUL_DIR/autonomy.yaml" ]; then
    log "soul: $SOUL_DIR смонтирован (read-only идентичность)"
else
    log "soul: $SOUL_DIR недоступен — слой не активен"
fi

# --- этап 3: сторож (Смотритель, режим наблюдения) ---
# Keeper всегда живёт вшитым; никаких действий до решения владельца (W-337).
if [ -x "$KEEPER" ] && ! pgrep -f "kquant-keeper" >/dev/null 2>&1; then
    nohup "$KEEPER" >> "$LOGDIR/keeper.log" 2>&1 &
    log "keeper запущен (режим наблюдения)"
fi

# --- этап 4: лок от дублей (r12: только монотонное время) ---
LOCK="$KVANT_BASE_DIR/state/boot_running"
NOW_UP=$(upsec)
if [ -f "$LOCK" ]; then
    LT=$(cat "$LOCK" 2>/dev/null || echo 0)
    case "$LT" in *[!0-9]*|"") LT=0;; esac
    if [ "$((NOW_UP - LT))" -lt 600 ] 2>/dev/null; then
        log "boot_running свежий (uptime-дельта $((NOW_UP - LT))s) — стек уже поднимается, выходим"
        exit 0
    fi
fi
echo "$NOW_UP" > "$LOCK"

# r12: стираем устаревшие PID-файлы стека СТРОГО после прохода лока:
# после reboot держатели живых PID больше не существуют, иначе kquant-keeper
# даёт ложные тревоги в alerts.jsonl сразу после перезагрузки.
rm -f "$KVANT_BASE_DIR/state/llama-server.pid" "$KVANT_BASE_DIR/state/kvant-brain.pid"

# --- r12: PID-синхронизация (атомарная запись: .tmp + mv) ---
write_pid_atomic(){
    P="$1"; F="$2"
    [ -n "$P" ] || return 1
    case "$P" in *[!0-9]*) return 1;; esac
    echo "$P" > "$F.tmp" 2>/dev/null || return 1
    mv -f "$F.tmp" "$F" 2>/dev/null
}
# r12: PID слушателя порта без внешних тулов: inode сокета из /proc/net/tcp
# (поле 10), затем поиск держателя fd по /proc/*/fd/readlink.
port_pid(){
    H=$(printf '%04X' "$1")
    INO=""
    for NETF in /proc/net/tcp /proc/net/tcp6; do
        L=$(grep -E "^[[:space:]]*[0-9]+:[[:space:]]+[0-9A-F]+:$H[[:space:]]" "$NETF" 2>/dev/null | grep -E "[[:space:]]0A[[:space:]]" | head -n1)
        [ -n "$L" ] && INO=$(echo "$L" | cut -d' ' -f10) && break
    done
    [ -n "$INO" ] || return 1
    for D in /proc/[0-9]*; do
        [ -r "$D/fd" ] || continue
        for F in "$D/fd"/*; do
            T=$(readlink "$F" 2>/dev/null) || continue
            case "$T" in
                socket:\[$INO\]) echo "${D#/proc/}"; return 0 ;;
            esac
        done
    done
    return 1
}

# --- helper: порт LISTEN без внешних тулов (toybox-nc может отсутствовать) ---
# Порты в /proc/net/tcp: hex big-endian; state 0A = LISTEN.
port_listen(){
    H=$(printf '%04X' "$1")
    grep -qs -E "^[[:space:]]*[0-9]+:[[:space:]]+[0-9A-F]{8}:$H[[:space:]]" /proc/net/tcp && return 0
    grep -qs -E "^[[:space:]]*[0-9]+:[[:space:]]+[0-9A-F]{32}:$H[[:space:]]" /proc/net/tcp6 && return 0
    return 1
}
wait_port(){
    PORT=$1; DEADLINE=$(( $(upsec) + STAGE_WAIT ))
    while [ "$(upsec)" -lt "$DEADLINE" ]; do
        port_listen "$PORT" && return 0
        sleep 2
    done
    return 1
}

# --- этап 5: payload (Квант) ---
if [ ! -f "$LLAMA_RUN" ]; then
    log "!! нет $LLAMA_RUN — payload не развёрнут; слой ждёт"
    rm -f "$LOCK"
    exit 0
fi

# --- r12: FULL_OS — не блокировать GPU на старте system_server/zygote ---
# Инференс llama-server и surfaceflinger конкурируют за Adreno на самых
# нагруженных секундах загрузки; ждём boot_completed (лимит 60 с, fail-closed).
if [ -f /system/kvant/FULL_OS.flag ]; then
    if [ "$(getprop sys.boot_completed 2>/dev/null)" = "1" ]; then
        log "FULL_OS: boot_completed=1 — GPU свободен, поднимаем стек"
    else
        log "FULL_OS: ждём sys.boot_completed=1 (инференс не должен блокировать surfaceflinger/zygote)"
        bc=0
        while [ "$bc" -lt 60 ]; do
            [ "$(getprop sys.boot_completed 2>/dev/null)" = "1" ] && break
            sleep 2; bc=$((bc+2))
        done
        if [ "$(getprop sys.boot_completed 2>/dev/null)" = "1" ]; then
            log "FULL_OS: boot_completed=1 после ${bc}s — поднимаем стек"
        else
            log "!! FULL_OS: sys.boot_completed не выставился за 60s — стек НЕ запускаем (fail-closed)"
            rm -f "$LOCK"
            exit 1
        fi
    fi
fi

# --- r12: вендорские ускорители в LD_LIBRARY_PATH (Adreno/Hexagon) ---
# llama-server ищет Vulkan/ICD и вендорские hw-библиотеки; в DSU /vendor и
# /odm принадлежат HyperOS-разделу устройства, не GSI.
export LD_LIBRARY_PATH="/vendor/lib64:/vendor/lib64/hw:/odm/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
log "gpu: LD_LIBRARY_PATH дополнен вендорскими путями ускорителей"

# --- этап 6: llama-server на Android-сайде ---
if ! port_listen 11435; then
    log "llama: запуск (run-скрипт через sh, shebang игнорируется)"
    ( KVANT_BASE_DIR="$KVANT_BASE_DIR" \
      PREFIX=/data/kvant/.kvsvc \
      sh "$LLAMA_RUN" >> "$LOGDIR/llama.log" 2>&1 ) &
    if wait_port "$LLAMA_PORT"; then
        log "llama: порт $LLAMA_PORT поднят"
        LP=$(port_pid "$LLAMA_PORT")
        if [ -n "$LP" ]; then
            write_pid_atomic "$LP" "$KVANT_BASE_DIR/state/llama-server.pid" \
                && log "llama: pid=$LP (pid-файл обновлён, атомарно)"
        else
            P=$(cat "$KVANT_BASE_DIR/state/llama-server.pid" 2>/dev/null || true)
            [ -n "$P" ] && log "llama: pid-файл оставлен от run-скрипта ($P)" \
                || log "llama: pid по сокету не найден и pid-файла нет (run не писал)"
        fi
    else
        log "!! llama: $LLAMA_PORT не поднялся за ${STAGE_WAIT}s — смотрим tail $LOGDIR/llama.log"
        tail -n 5 "$LOGDIR/llama.log" 2>/dev/null >> "$LOG" || true
        rm -f "$LOCK"
        log "llama не поднялся: brain не запускаем (без модели мозг бесполезен)"
        exit 1
    fi
else
    log "llama: порт $LLAMA_PORT уже поднят"
    LP=$(port_pid "$LLAMA_PORT")
    [ -n "$LP" ] && write_pid_atomic "$LP" "$KVANT_BASE_DIR/state/llama-server.pid" \
        && log "llama: pid=$LP (pid-файл обновлён, атомарно)"
fi

# --- этап 7: bind-mount Кванта в rootfs (brain видит код и state) ---
if [ ! -d "$ROOTFS/srv/kvant" ]; then
    mkdir -p "$ROOTFS/srv/kvant" 2>/dev/null || true
fi
if ! grep -qs "$ROOTFS/srv/kvant" /proc/mounts; then
    mount --bind "$KVANT_BASE_DIR" "$ROOTFS/srv/kvant" \
        && log "bind: $KVANT_BASE_DIR -> $ROOTFS/srv/kvant" \
        || { log "!! bind mount не удался — brain не запускаем"; rm -f "$LOCK"; exit 1; }
else
    log "bind: уже смонтировано"
fi

# --- r12: системные псевдо-ФС для chroot ---
# Python 3.12 и его библиотеки (ssl, psutil, subprocess, multiprocessing) без
# /dev/urandom, /proc и /dev/shm падают ещё до main.py. Монтируем идемпотентно.
fs_mounted(){
    M="$1"
    mountpoint -q "$M" 2>/dev/null && return 0
    grep -qsF " $M " /proc/mounts
    return $?
}
mount_rootfs_fs(){
    mkdir -p "$ROOTFS/proc" "$ROOTFS/sys" "$ROOTFS/dev/pts" "$ROOTFS/dev/shm" 2>/dev/null || true
    if fs_mounted "$ROOTFS/proc"; then
        log "mount: $ROOTFS/proc уже смонтирован"
    else
        mount -t proc proc "$ROOTFS/proc" \
            && log "mount: proc -> $ROOTFS/proc" \
            || log "!! mount: proc НЕ смонтирован (python может не подняться)"
    fi
    if fs_mounted "$ROOTFS/sys"; then
        log "mount: $ROOTFS/sys уже смонтирован"
    else
        mount -t sysfs sysfs "$ROOTFS/sys" \
            && log "mount: sysfs -> $ROOTFS/sys" \
            || log "!! mount: sysfs НЕ смонтирован"
    fi
    if fs_mounted "$ROOTFS/dev"; then
        log "mount: $ROOTFS/dev уже смонтирован (bind)"
    else
        mount --bind /dev "$ROOTFS/dev" \
            && log "mount: bind /dev -> $ROOTFS/dev" \
            || log "!! mount: bind /dev НЕ удался (urandom/kgsl в chroot недоступны)"
    fi
    if fs_mounted "$ROOTFS/dev/pts"; then
        log "mount: $ROOTFS/dev/pts уже смонтирован"
    else
        mount --bind /dev/pts "$ROOTFS/dev/pts" \
            && log "mount: bind /dev/pts -> $ROOTFS/dev/pts" \
            || log "!! mount: bind /dev/pts НЕ удался (ptmx в chroot без pts)"
    fi
    if fs_mounted "$ROOTFS/dev/shm"; then
        log "mount: $ROOTFS/dev/shm уже смонтирован"
    else
        mount -t tmpfs -o mode=1777 tmpfs "$ROOTFS/dev/shm" \
            && log "mount: tmpfs -> $ROOTFS/dev/shm" \
            || log "!! mount: tmpfs dev/shm НЕ удался (multiprocessing/posix_ipc пострадают)"
    fi
}
mount_rootfs_fs

# --- этап 8: brain в chroot ---
if [ ! -x "$ROOTFS/opt/python312/bin/python3.12" ]; then
    log "!! нет python3.12 в rootfs — brain не запускаем"
    rm -f "$LOCK"
    exit 1
fi
if ! port_listen "$BRAIN_PORT"; then
    log "brain: запуск в chroot (main.py, exec — PID совпадает с $!)"
    # exec внутри sh -c: PID процесса sh равен PID питон-процесса — $! достоверен.
    chroot "$ROOTFS" /usr/bin/sh -c "cd /srv/kvant && KVANT_LLM_PORT='$LLAMA_PORT' KVANT_BASE_DIR=/srv/kvant PYTHONUNBUFFERED=1 exec /opt/python312/bin/python3.12 -u main.py" \
        >> "$LOGDIR/brain.log" 2>&1 &
    BPID=$!
    if write_pid_atomic "$BPID" "$KVANT_BASE_DIR/state/kvant-brain.pid"; then
        log "brain: pid=$BPID (pid-файл записан атомарно)"
    else
        log "!! brain: pid-файл не записан ($KVANT_BASE_DIR/state/kvant-brain.pid)"
    fi
    if wait_port "$BRAIN_PORT"; then
        log "brain: порт $BRAIN_PORT поднят"
    else
        log "!! brain: $BRAIN_PORT не поднялся за ${STAGE_WAIT}s"
        tail -n 5 "$LOGDIR/brain.log" 2>/dev/null >> "$LOG" || true
    fi
else
    log "brain: порт $BRAIN_PORT уже поднят"
    BPP=$(port_pid "$BRAIN_PORT")
    [ -n "$BPP" ] && write_pid_atomic "$BPP" "$KVANT_BASE_DIR/state/kvant-brain.pid" \
        && log "brain: pid=$BPP (pid-файл обновлён, атомарно)"
fi

rm -f "$LOCK"
log "=== kvant-boot (K-C) завершён: llama=$(port_listen $LLAMA_PORT && echo up || echo DOWN) brain=$(port_listen $BRAIN_PORT && echo up || echo DOWN) ==="

# --- r10: диагностика в /metadata (читается офлайн после возврата в HyperOS) ---
{
    echo "--- diag $(date '+%F %T')"
    echo "display.id=$(getprop ro.build.display.id 2>/dev/null)"
    echo "ro.product.brand=$(getprop ro.product.brand 2>/dev/null)"
    echo "ro.product.model=$(getprop ro.product.model 2>/dev/null)"
    echo "ro.lineage.version=$(getprop ro.lineage.version 2>/dev/null)"
    echo "anim /system/media: $(stat -c %s /system/media/bootanimation.zip 2>/dev/null || echo absent)"
    echo "anim /product/media: $(stat -c %s /product/media/bootanimation.zip 2>/dev/null || echo absent)"
    echo "soul: $(cat /system/kvant/soul/VERSION 2>/dev/null || echo absent)"
    echo "--- dmesg avc/kvant (tail)"
    dmesg 2>/dev/null | grep -iE 'avc|kvant' | tail -n 30
    echo "--- end diag"
} >> "$META_LOG" 2>/dev/null || true
