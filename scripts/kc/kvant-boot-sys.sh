#!/system/bin/sh
# K-C (W-335): загрузчик несущего слоя KVANT OS, ВШИТЫЙ в образ (не KSU-overlay).
# Отличие от W-338a v3: wait /data вместо sys.boot_completed — без system_server
# boot_completed не выставляется никогда (w335_full_plan.md: late_start/wait /data).
# Секретов не содержит (правило 0.4).
#
# Схема подъёма (v3, как в W-338a):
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

# --- этап 4: лок от дублей ---
LOCK="$KVANT_BASE_DIR/state/boot_running"
NOW=$(date +%s)
if [ -f "$LOCK" ]; then
    LT=$(stat -c %Y "$LOCK" 2>/dev/null || echo 0)
    if [ $((NOW - LT)) -lt 600 ]; then
        log "boot_running свежий — стек уже поднимается, выходим"
        exit 0
    fi
fi
echo "$NOW" > "$LOCK"

# --- helper: порт LISTEN без внешних тулов (toybox-nc может отсутствовать) ---
# Порты в /proc/net/tcp: hex big-endian; state 0A = LISTEN.
port_listen(){
    H=$(printf '%04X' "$1")
    grep -qs -E "^[[:space:]]*[0-9]+:[[:space:]]+[0-9A-F]{8}:$H[[:space:]]" /proc/net/tcp && return 0
    grep -qs -E "^[[:space:]]*[0-9]+:[[:space:]]+[0-9A-F]{32}:$H[[:space:]]" /proc/net/tcp6 && return 0
    return 1
}
wait_port(){
    PORT=$1; DEADLINE=$(( $(date +%s) + STAGE_WAIT ))
    while [ "$(date +%s)" -lt "$DEADLINE" ]; do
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

# --- этап 6: llama-server на Android-сайде ---
if ! port_listen 11435; then
    log "llama: запуск (run-скрипт через sh, shebang игнорируется)"
    ( KVANT_BASE_DIR="$KVANT_BASE_DIR" \
      PREFIX=/data/kvant/.kvsvc \
      sh "$LLAMA_RUN" >> "$LOGDIR/llama.log" 2>&1 ) &
    if wait_port "$LLAMA_PORT"; then
        log "llama: порт $LLAMA_PORT поднят"
        P=$(cat "$KVANT_BASE_DIR/state/llama-server.pid" 2>/dev/null || true)
        [ -n "$P" ] && log "llama: pid=$P" || log "llama: pid-файла нет (run не писал)"
    else
        log "!! llama: $LLAMA_PORT не поднялся за ${STAGE_WAIT}s — смотрим tail $LOGDIR/llama.log"
        tail -n 5 "$LOGDIR/llama.log" 2>/dev/null >> "$LOG" || true
        rm -f "$LOCK"
        log "llama не поднялся: brain не запускаем (без модели мозг бесполезен)"
        exit 1
    fi
else
    log "llama: порт $LLAMA_PORT уже поднят"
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
if [ ! -x "$ROOTFS/opt/python312/bin/python3.12" ]; then
    log "!! нет python3.12 в rootfs — brain не запускаем"
    rm -f "$LOCK"
    exit 1
fi
if ! port_listen "$BRAIN_PORT"; then
    log "brain: запуск в chroot (main.py)"
    chroot "$ROOTFS" /usr/bin/sh -c 'cd /srv/kvant && KVANT_LLM_PORT="'"$LLAMA_PORT"'" KVANT_BASE_DIR=/srv/kvant PYTHONUNBUFFERED=1 nohup /opt/python312/bin/python3.12 -u main.py' \
        >> "$LOGDIR/brain.log" 2>&1 &
    if wait_port "$BRAIN_PORT"; then
        log "brain: порт $BRAIN_PORT поднят"
    else
        log "!! brain: $BRAIN_PORT не поднялся за ${STAGE_WAIT}s"
        tail -n 5 "$LOGDIR/brain.log" 2>/dev/null >> "$LOG" || true
    fi
else
    log "brain: порт $BRAIN_PORT уже поднят"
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
