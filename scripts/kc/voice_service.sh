#!/system/bin/sh
# K-V (W-339 draft): стартер голосового контура KVANT (vosk STT + piper TTS).
# Прямой доступ к /dev/snd НЕ используется (конфликт с AudioFlinger/HAL):
# работает через стандартный аудиостек Android —
#   TTS: piper синтезирует WAV -> воспроизведение termux-media-player (AudioFlinger);
#   STT: termux-microphone-record (AudioRecord) -> vosk офлайн-распознавание.
# Включается владельцем файлом $KVANT_BASE_DIR/VOICE_ENABLED (W-337).
# Воркеров здесь не форкаем: запуск STT/TTS-контурных демонов — забота brain
# (main.py, существующий sensory-слой). Скрипт — проверка окружения и отчёт.
# Секретов не содержит (правило 0.4).
KVANT_BASE_DIR="${KVANT_BASE_DIR:-/data/kvant}"
LOGDIR="${LOGDIR:-$KVANT_BASE_DIR/logs}"
LOG="${LOG:-$LOGDIR/voice.log}"
mkdir -p "$LOGDIR" 2>/dev/null || true
log(){ echo "[$(date '+%F %T')] voice: $*" >> "$LOG" 2>/dev/null || true; }

PROP="${KVANT_PROP:-$KVANT_BASE_DIR/kvant.prop}"
TTS=$(sed -n 's/^kvant.voice.tts=//p' "$PROP" 2>/dev/null | head -n1)
STT=$(sed -n 's/^kvant.voice.stt=//p' "$PROP" 2>/dev/null | head -n1)
log "tts=${TTS:-unset} stt=${STT:-unset}"

if [ ! -f "$KVANT_BASE_DIR/VOICE_ENABLED" ]; then
    log "VOICE_ENABLED отсутствует — голосовой контур не активируется (W-337)"
    exit 0
fi

TTS_OK=0; STT_OK=0
if command -v termux-media-player >/dev/null 2>&1; then
    log "аудио-стек: termux-media-player доступен (AudioFlinger, не /dev/snd)"
else
    log "!! termux-api (termux-media-player) недоступен — воспроизведение не активен"
fi

PIPER_ROOT="$KVANT_BASE_DIR/deployment/termux/piper"
if [ -x "$PIPER_ROOT/piper" ]; then
    log "piper: бинарник найден ($PIPER_ROOT/piper); голос ${TTS#piper:} или по умолчанию"
    TTS_OK=1
else
    log "!! piper не найден в $PIPER_ROOT — TTS не активен"
fi

VOSK_ROOT="$KVANT_BASE_DIR/deployment/termux/vosk"
if [ -d "$VOSK_ROOT/ru-small-0.22" ]; then
    log "vosk: модель ru-small-0.22 найдена ($VOSK_ROOT/ru-small-0.22)"
    STT_OK=1
else
    log "!! модель vosk ru-small-0.22 не найдена в $VOSK_ROOT — STT не активен"
fi

log "статус: tts=${TTS_OK} stt=${STT_OK}; запуск воркеров — brain (main.py)"
exit 0
