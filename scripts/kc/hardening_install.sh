#!/usr/bin/env bash
# W-335f: установка VPN-клиентов и сейфа паролей на телефоне.
# Требует: root (KernelSU Next), curl, python3 (Termux или system).
# Ставит:
#   - AmneziaVPN (клиент Амнезии: WireGuard/AmneziaWG-подключение к своему серверу)
#   - WireGuard (официальный клиент, второй вариант VPN)
#   - KeePassDX (локальный сейф паролей, шифрование своей парольной фразой)
# Запуск: sudo bash hardening_install.sh
set -euo pipefail

DEST=/data/local/tmp/kvant_apks
mkdir -p "$DEST"
cd "$DEST"

fdroid_latest() {
  code=$(curl -fsSL --retry 3 "https://f-droid.org/api/v1/packages/$1" \
    | python3 -c "import sys,json;print(json.load(sys.stdin)['suggestedVersionCode'])")
  echo "https://f-droid.org/repo/${1}_${code}.apk"
}

fetch() { # fetch <url> <имя>
  echo "--- качаю $2"
  curl -L --fail --retry 3 --connect-timeout 30 -o "$2" "$1"
  if [ "$(head -c2 "$2")" != "PK" ]; then
    echo "FAIL: $2 не является APK"; exit 1
  fi
  sha256sum "$2"
}

# WireGuard — официальный клиент, классический WG-профиль с ключами
fetch "$(fdroid_latest com.wireguard.android)" wireguard.apk

# KeePassDX — локальный сейф: база паролей на устройстве, без облака
fetch "$(fdroid_latest com.kunzisoft.keepass.free)" keepassdx.apk

# AmneziaVPN — клиент для AmneziaWG (устойчив к блокировкам), с GitHub releases
tag=$(curl -fsSL --retry 3 "https://api.github.com/repos/amnezia-vpn/amnezia-client/releases/latest" \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['tag_name'])")
echo "--- AmneziaVPN release: $tag"
url=$(curl -fsSL "https://api.github.com/repos/amnezia-vpn/amnezia-client/releases/tags/$tag" \
  | python3 -c "
import sys, json
rel = json.load(sys.stdin)
for a in rel['assets']:
    n = a['name'].lower()
    if 'android' in n and 'arm64' in n and n.endswith('.apk'):
        print(a['browser_download_url']); break
else:
    sys.exit(1)
")
fetch "$url" amnezia.apk

echo "--- установка APK (root)"
for a in wireguard.apk keepassdx.apk amnezia.apk; do
  pm install -r "$DEST/$a"
done

echo "OK: VPN-клиенты и сейф установлены."
echo "Дальше по доке docs/w335f_hardening.md:"
echo "  1) KeePassDX — создать базу, парольная фраза не хранится нигде кроме твоей головы"
echo "  2) AmneziaVPN — настроить AmneziaWG на своём сервере"
echo "  3) WireGuard — включить Постоянная VPN + Блокировать подключения без VPN"
