#!/system/bin/sh
# KVANT W-340: инициализация голосового контура реального времени.
# Каркас (carcass): исполнителя (обёртку Vosk STT + Piper TTS) ищем в payload
# Кванта; пока его нет — сервис только логирует и выходит (init перезапустит
# kvant_voice при следующем boot — oneshot не зацикливает).
# Секретов не содержит (правило 0.4). Прямой доступ к /dev/snd/* — через
# группу audio в kvant_voice.rc и permissive-домен kvant_t.
KVANT_BASE_DIR="${KVANT_BASE_DIR:-/data/kvant}"
LOGDIR="${LOGDIR:-$KVANT_BASE_DIR/logs}"
LOG="${LOG:-$LOGDIR/voice.log}"
META_LOGDIR="/metadata/kvant/logs"
mkdir -p "$LOGDIR" "$META_LOGDIR" 2>/dev/null || true
SOUL_PROP="/system/kvant/soul/kvant.prop"
KVANT_TTS=$(grep -E '^kvant\.voice\.tts=' "$SOUL_PROP" 2>/dev/null | cut -d= -f2-)
KVANT_STT=$(grep -E '^kvant\.voice\.stt=' "$SOUL_PROP" 2>/dev/null | cut -d= -f2-)
KVANT_TTS="${KVANT_TTS:-piper:dmitri}"
KVANT_STT="${KVANT_STT:-vosk:ru-small-0.22}"

log(){
    m="$*"
    ts="[$(date '+%F %T')]"
    echo "$ts $m" >> "$LOG" 2>/dev/null || true
    echo "$ts $m" >> "$META_LOGDIR/voice.log" 2>/dev/null || true
}

log "kvant-voice: старт (tts=$KVANT_TTS stt=$KVANT_STT)"

# Voice-контур на Android-сайде рядом с llama-server (bionic-процессам
# прямой доступ к /dev/snd/*); в chroot звук не заводим — меньше зависимостей.
VOICE_ENTRY="${KVANT_VOICE_ENTRY:-$KVANT_BASE_DIR/deployment/termux/voice/run}"
if [ ! -f "$VOICE_ENTRY" ]; then
    log "kvant-voice: исполнителя нет ($VOICE_ENTRY) — контур не запускаем, слой ждёт"
    exit 0
fi

nohup env KVANT_TTS="$KVANT_TTS" KVANT_STT="$KVANT_STT" \
    KVANT_BASE_DIR="$KVANT_BASE_DIR" \
    sh "$VOICE_ENTRY" >> "$LOGDIR/voice.log" 2>&1 &
VP=$!
if [ -n "$VP" ]; then
    echo "$VP" > "$KVANT_BASE_DIR/state/voice.pid.tmp" 2>/dev/null \
        && mv -f "$KVANT_BASE_DIR/state/voice.pid.tmp" "$KVANT_BASE_DIR/state/voice.pid" 2>/dev/null \
        || true
    log "kvant-voice: контур запущен (pid=$VP)"
fi
exit 0
