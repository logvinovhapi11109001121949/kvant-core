# K-C (W-335): загрузчик несущего слоя KVANT OS, ВШИТЫЙ в образ (не KSU-overlay).
# v4.2 (r12.1): объединение параллельной r12-реализации (0d76980a) и v4 (7d13d316):
# (1) идемпотентные системные монтирования в chroot (proc/sysfs/dev, dev/pts,
# dev/shm с mode=1777, bind /vendor) — без них python3.12 и его библиотеки (ssl,
# psutil, subprocess, multiprocessing) падают из-за отсутствия /dev/urandom,
# /proc и /dev/shm; (2) синхронизация pid-файлов со сторожем: сброс устаревших
# pid после lock-гейта, атомарная запись write_pid_atomic; llama: pgrep -x
# llama-server с fallback на port_pid (поиск по inode сокета в /proc/net/tcp);
# brain: exec в sh -c — PID sh равен PID питона, $! достоверен, port_pid как
# резерв при "уже поднят"; (3) монотонное время ядра /proc/uptime вместо date +%s
# — RTC на ранней загрузке скакает с 1970; (4) GPU-гейт FULL_OS: ожидание
# sys.boot_completed (макс 60с, жёсткий fail-closed, без эвристических пауз)
# — llama-server не конкурирует за GPU с zygote/surfaceflinger; (5) LD_LIBRARY_PATH вендорских
# ускорителей (Adreno/Hexagon) из HyperOS-раздела.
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
# r12: GPU-гейт и лок:
FULL_OS_FLAG="${FULL_OS_FLAG:-/system/kvant/FULL_OS.flag}"
# r19-аудит: 600 (было 60) — первый DSU-бут со свежим userdata тратит 2-5+ мин
# на setup+dexopt до sys.boot_completed=1; 60с гарантированно роняли слой.
# Перекрывается переменной окружения KVANT_BOOT_WAIT_MAX (осознанное решение —
# по умолчанию fail-closed окно теперь 10 мин).
BOOT_WAIT_MAX=${KVANT_BOOT_WAIT_MAX:-600}
LOCK_AGE_MAX=${KVANT_BOOT_LOCK_AGE_MAX:-600}

log(){
    m="$*"
    ts="[$(date '+%F %T')]"
    echo "$ts $m" >> "$LOG" 2>/dev/null || echo "kvant-boot: $m" > /dev/kmsg 2>/dev/null
    echo "$ts $m" >> "$META_LOG" 2>/dev/null
}
# r10: маркер старта пишем сразу, до ожидания /data — по нему видно,
# что init вообще поднял kvant_boot (в DSU userdata мы его не увидим офлайн).
log "kvant-boot: сервис стартовал (uptime=$(cut -d ' ' -f1 /proc/uptime 2>/dev/null))"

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

# --- helper: монотонное время ядра (r12) ---
# RTC на ранней загрузке может скакать с 1970 (до синхронизации NTP), поэтому все
# интервалы меряем по /proc/uptime (целые секунды до точки).
now_uptime(){
    cut -d. -f1 /proc/uptime 2>/dev/null || echo 0
}

# --- этап 4: лок от дублей ---
LOCK="$KVANT_BASE_DIR/state/boot_running"
NOW=$(now_uptime)
if [ -f "$LOCK" ]; then
    LT=$(cat "$LOCK" 2>/dev/null || echo 0)
    # старый формат lock (unix-time > 100000000) трактуем как устаревший (r12)
    if [ "$LT" -gt 100000000 ]; then
        log "lock в старом формате (unix-time) — считаем устаревшим"
        LT=$((NOW + LOCK_AGE_MAX))
    fi
    if [ $((NOW - LT)) -lt $LOCK_AGE_MAX ]; then
        log "boot_running свежий — стек уже поднимается, выходим"
        exit 0
    fi
fi
echo "$NOW" > "$LOCK"

# r12: сброс устаревших pid-файлов сразу после lock-гейта — исключает ложные
# тревоги в alerts.jsonl после перезагрузки (pid прошлого бута не валиден).
rm -f "$KVANT_BASE_DIR/state/llama-server.pid" "$KVANT_BASE_DIR/state/kvant-brain.pid" 2>/dev/null || true

# r12: PID-синхронизация (атомарная запись: .tmp + mv)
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

# --- helper: идемпотентные системные монтирования в chroot (r12) ---
# Все операции повторяемые (mountpoint -q с fallback на /proc/mounts), ошибки
# логируются, но не роняют загрузку (brain лучше запустить частично, чем не запустить вовсе).
is_mounted(){
    if command -v mountpoint >/dev/null 2>&1; then
        mountpoint -q "$1"
    else
        grep -qs " $1 " /proc/mounts
    fi
}
mount_rootfs(){
    mkdir -p "$ROOTFS/proc" "$ROOTFS/sys" "$ROOTFS/dev" "$ROOTFS/dev/pts" \
        "$ROOTFS/dev/shm" "$ROOTFS/vendor" 2>/dev/null || true
    is_mounted "$ROOTFS/proc" || \
        { mount -t proc proc "$ROOTFS/proc" 2>/dev/null \
            && log "mount: proc -> chroot" \
            || log "!! mount proc не удался (python: subprocess/multiprocessing)"; }
    is_mounted "$ROOTFS/sys" || \
        { mount -t sysfs sysfs "$ROOTFS/sys" 2>/dev/null \
            && log "mount: sysfs -> chroot" \
            || log "!! mount sysfs не удался"; }
    is_mounted "$ROOTFS/dev" || \
        { mount --bind /dev "$ROOTFS/dev" 2>/dev/null \
            && log "mount: bind /dev -> chroot (urandom/null/zero)" \
            || log "!! bind /dev не удался (python: ssl требует /dev/urandom)"; }
    is_mounted "$ROOTFS/dev/pts" || \
        { mount --bind /dev/pts "$ROOTFS/dev/pts" 2>/dev/null \
            && log "mount: bind /dev/pts -> chroot" \
            || log "!! bind /dev/pts не удался (python: терминальные pty)"; }
    is_mounted "$ROOTFS/dev/shm" || \
        { mount -t tmpfs -o mode=1777 tmpfs "$ROOTFS/dev/shm" 2>/dev/null \
            && log "mount: tmpfs /dev/shm -> chroot" \
            || log "!! mount /dev/shm не удался (python: multiprocessing)"; }
    is_mounted "$ROOTFS/vendor" || \
        { mount --bind /vendor "$ROOTFS/vendor" 2>/dev/null \
            && log "mount: bind /vendor -> chroot (для LD_LIBRARY_PATH ускорителей)" \
            || log "!! bind /vendor не удался (вендорные либы GPU недоступны в chroot)"; }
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
    PORT=$1; DEADLINE=$(( $(now_uptime) + STAGE_WAIT ))
    while [ "$(now_uptime)" -lt "$DEADLINE" ]; do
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

# --- r12.1: GPU-гейт (только FULL_OS) — жёсткий fail-closed (как 0d76980a):
# без эвристических пауз; llama стартует ТОЛЬКО после sys.boot_completed=1 ---
if [ -f "$FULL_OS_FLAG" ]; then
    if [ "$(getprop sys.boot_completed 2>/dev/null)" != "1" ]; then
        log "FULL_OS: ждём sys.boot_completed=1 (инференс не должен блокировать surfaceflinger/zygote)"
        i=0
        while [ "$i" -lt $BOOT_WAIT_MAX ]; do
            [ "$(getprop sys.boot_completed 2>/dev/null)" = "1" ] && break
            sleep 2; i=$((i+2))
        done
        if [ "$(getprop sys.boot_completed 2>/dev/null)" != "1" ]; then
            log "!! FULL_OS: sys.boot_completed не выставился за ${BOOT_WAIT_MAX}s — стек НЕ запускаем (fail-closed)"
            rm -f "$LOCK"
            exit 1
        fi
        log "FULL_OS: boot_completed=1 после ${i}s — запуск llama без паузы"
    else
        log "FULL_OS: boot_completed=1 на входе — запуск llama без паузы"
    fi
fi

# --- r12: вендорские ускорители в LD_LIBRARY_PATH (Adreno/Hexagon) ---
# llama-server ищет Vulkan/ICD и вендорские hw-библиотеки; в DSU /vendor и
# /odm принадлежат HyperOS-разделу устройства, не GSI.
export LD_LIBRARY_PATH="/vendor/lib64:/vendor/lib64/hw:/odm/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
log "gpu: LD_LIBRARY_PATH дополнен вендорскими путями ускорителей"

# --- этап 6: llama-server на Android-сайде ---
if ! port_listen "$LLAMA_PORT"; then
    log "llama: запуск (run-скрипт через sh, shebang игнорируется)"
    ( KVANT_BASE_DIR="$KVANT_BASE_DIR" \
      PREFIX=/data/kvant/.kvsvc \
      sh "$LLAMA_RUN" >> "$LOGDIR/llama.log" 2>&1 ) &
    if wait_port "$LLAMA_PORT"; then
        log "llama: порт $LLAMA_PORT поднят"
        # r12: реальный pid процесса (не wrapper-скрипта run) — pgrep по точному имени
        LP=$(pgrep -x llama-server 2>/dev/null | head -n 1 || true)
        [ -z "$LP" ] && LP=$(port_pid "$LLAMA_PORT" 2>/dev/null || true)
        if [ -n "$LP" ] && write_pid_atomic "$LP" "$KVANT_BASE_DIR/state/llama-server.pid"; then
            log "llama: pid=$LP записан атомарно (pgrep/port_pid)"
        else
            P=$(cat "$KVANT_BASE_DIR/state/llama-server.pid" 2>/dev/null || true)
            [ -n "$P" ] && log "llama: pid=$P (run-скрипт)" || log "llama: pid определить не удалось"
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
    # r12: если pid-файла нет (сброшен на этом буте) — восстановить из pgrep
    LP=$(pgrep -x llama-server 2>/dev/null | head -n 1 || true)
    [ -z "$LP" ] && LP=$(port_pid "$LLAMA_PORT" 2>/dev/null || true)
    if [ -n "$LP" ] && write_pid_atomic "$LP" "$KVANT_BASE_DIR/state/llama-server.pid"; then
        log "llama: pid=$LP синхронизирован (pgrep/port_pid)"
    fi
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

# --- этап 8: brain в chroot ---
# r12: системные монтирования внутрь chroot ДО запуска python3.12
mount_rootfs
if [ ! -x "$ROOTFS/opt/python312/bin/python3.12" ]; then
    log "!! нет python3.12 в rootfs — brain не запускаем"
    rm -f "$LOCK"
    exit 1
fi
if ! port_listen "$BRAIN_PORT"; then
    log "brain: запуск в chroot (main.py, exec — PID совпадает с $!)"
    # exec внутри sh -c: PID процесса sh равен PID питон-процесса — $! достоверен.
    chroot "$ROOTFS" /usr/bin/sh -c 'cd /srv/kvant && KVANT_LLM_PORT="'"$LLAMA_PORT"'" KVANT_BASE_DIR=/srv/kvant PYTHONUNBUFFERED=1 exec /opt/python312/bin/python3.12 -u main.py' \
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
    BPP=$(port_pid "$BRAIN_PORT" 2>/dev/null || true)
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
