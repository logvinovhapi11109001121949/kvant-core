#!/usr/bin/env bash
# W-335f: мост Кванта через Tor (onion-адрес) + токен доступа.
# Это закрывает две дыры сразу:
#   1) подключение к localhost.run светило реальный IP — теперь мост наружу не выходит вообще,
#      только как hidden service внутри Тора;
#   2) к мосту теперь нужен токен (KVANT_TOKEN), иначе любой найденный адрес бесполезен.
#
# Требует: tor в Termux (pkg install tor openssl), мост слушает 127.0.0.1:8765.
# Запуск: bash bridge_onion.sh   (из Termux; root не обязателен)
set -euo pipefail

ENVF=/data/kvant/kvant.env
CONF="$HOME/kvant_torrc"
HS="$HOME/kvant_hs"
BRIDGE_PORT=8765

# --- токен ---
if [ ! -f "$ENVF" ] || ! grep -q '^KVANT_TOKEN=' "$ENVF"; then
  mkdir -p /data/kvant
  tok=$(openssl rand -hex 32)
  printf 'KVANT_TOKEN=%s\n' "$tok" >> "$ENVF"
  chmod 600 "$ENVF"
  echo "токен сгенерирован. Сохрани его сейчас (больше не покажу):"
  echo "$tok"
else
  echo "токен уже есть в $ENVF (не показываю повторно)"
fi

# --- конфиг tor: hidden service на мост ---
[ -d "$HS" ] || mkdir -p "$HS"
{
  echo "SocksPort 9050"
  echo "DataDirectory $HOME/tor_data"
  echo "HiddenServiceDir $HS/"
  echo "HiddenServicePort $BRIDGE_PORT 127.0.0.1:$BRIDGE_PORT"
} > "$CONF"
chmod 600 "$CONF"

# --- запуск tor ---
if pgrep -f "kvant_torrc" > /dev/null 2>&1; then
  echo "tor уже запущен с этим конфигом"
else
  pkill -f "kvant_torrc" 2>/dev/null || true
  nohup tor -f "$CONF" > "$HOME/kvant_tor.log" 2>&1 &
  sleep 10
fi

if [ ! -f "$HS/hostname" ]; then
  echo "FAIL: onion-адрес не появился (смотри $HOME/kvant_tor.log)"
  exit 1
fi

echo "Мост Кванта доступен по onion:"
cat "$HS/hostname"
echo "порт: $BRIDGE_PORT"
echo ""
echo "Проверка снаружи (с другого устройства с Tor Browser или torsocks):"
echo "  curl --proxy socks5h://127.0.0.1:9050 http://<onion>:8765/health -H \"X-KVANT-Token: \$KVANT_TOKEN\""
echo ""
echo "Важно: мост БЕЗ токена отвечает только ошибкой — токен обязателен в каждом запросе."
