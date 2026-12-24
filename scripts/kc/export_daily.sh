#!/system/bin/sh
# W-335 r20: экспорт контекста дейли для сборки r20.
# Правило 0.4: наружу идут ТОЛЬКО код мозга (.py) и текстовый отчёт —
# модели, секреты и личные данные не выгружаются.
#
# Запуск (HyperOS, Termux):
#   su -c 'sh /sdcard/kvant_export.sh <PUT_URL_BRAIN> <PUT_URL_REPORT>'
# PUT-ссылки (Яндекс Диск) выдаёт ассистент. Без них файлы остаются на /sdcard.
set -u
OUT="/sdcard/kvant_export_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$OUT"
R="$OUT/report.txt"
log(){ echo "$*" | tee -a "$R"; }

log "=== KVANT daily export $(date '+%F %T') ==="

log "=== 1. Обзор /data/kvant ==="
du -sh /data/kvant >> "$R" 2>/dev/null || log "du: нет доступа"
ls -la /data/kvant >> "$R" 2>/dev/null || log "ls: нет доступа"

log "=== 2. Код мозга (.py) ==="
PY_LIST=$(find /data/kvant -maxdepth 2 -name '*.py' 2>/dev/null)
if [ -n "$PY_LIST" ]; then
  echo "$PY_LIST" >> "$R"
  tar -czf "$OUT/brain_code.tar.gz" -C / $(echo "$PY_LIST" | sed 's|^/||') 2>>"$R" || log "!! tar мозга не удался"
  sha256sum "$OUT/brain_code.tar.gz" >> "$R" 2>/dev/null
  ls -la "$OUT/brain_code.tar.gz" >> "$R" 2>/dev/null
else
  log "!! .py в /data/kvant не найдены — экспорт мозга невозможен"
fi

log "=== 3. Модели (.gguf) ==="
GGF=$(find /data/kvant -name '*.gguf' 2>/dev/null)
if [ -n "$GGF" ]; then
  echo "$GGF" | while read -r M; do
    ls -la "$M" >> "$R" 2>/dev/null
    sha256sum "$M" >> "$R" 2>/dev/null
  done
else
  log "gguf не найдены (модель могла лежать в .kvsvc — см. раздел 4)"
fi

log "=== 4. .kvsvc (Termux-префикс) ==="
ls -la /data/kvant/.kvsvc >> "$R" 2>/dev/null || log ".kvsvc: нет доступа"
find /data/kvant/.kvsvc -maxdepth 3 \( -name 'run' -o -name '*.gguf' \) >> "$R" 2>/dev/null || true

log "=== 5. Логи слоя (хвосты) ==="
for F in /data/kvant/logs/system_boot.log /data/kvant/logs/brain.log /data/kvant/logs/llama.log; do
  echo "--- $F" >> "$R"
  tail -n 30 "$F" >> "$R" 2>/dev/null || true
done
ls -la /metadata/kvant/logs >> "$R" 2>/dev/null || true

log "=== Итог ==="
ls -la "$OUT" >> "$R" 2>/dev/null
log "Отчёт: $R"
log "Мозг: $OUT/brain_code.tar.gz"

URL_B="${1:-}"
URL_R="${2:-}"
if [ -n "$URL_B" ] && [ -f "$OUT/brain_code.tar.gz" ]; then
  log "Загрузка мозга на Диск..."
  curl -sS --fail -T "$OUT/brain_code.tar.gz" "$URL_B" && log "мозг загружен ✓" || log "!! загрузка мозга не удалась (URL истёк? попроси новый у ассистента)"
fi
if [ -n "$URL_R" ]; then
  log "Загрузка отчёта на Диск..."
  curl -sS --fail -T "$R" "$URL_R" && log "отчёт загружен ✓" || log "!! загрузка отчёта не удалась"
fi
if [ -z "$URL_B" ] && [ -z "$URL_R" ]; then
  log "URL не заданы: файлы лежат в $OUT — пришли ассистенту путь"
fi
exit 0
