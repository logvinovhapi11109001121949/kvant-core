#!/usr/bin/env bash
# W-335f: шифровальный сейф KVANT — хранение секретов на телефоне.
# Алгоритм: AES-256-CBC + PBKDF2 (300 000 итераций) через openssl.
# Сейф лежит на /data/kvant (DE-область, шифруется FBE даже до первой разблокировки).
# Парольная фраза НЕ хранится нигде: только в твоей голове или в KeePassDX.
#
# Использование:
#   sudo bash kvant_vault.sh init              — создать сейф (спросит фразу)
#   sudo bash kvant_vault.sh set NAME          — добавить/обновить секрет (значение в stdin)
#   sudo bash kvant_vault.sh get NAME          — показать секрет
#   sudo bash kvant_vault.sh list              — имена секретов
#   sudo bash kvant_vault.sh backup SRC DST    — зашифровать произвольный файл/папку (tar.gz → enc)
# Пароль передаётся переменной окружения KVANT_VAULT_PASS (не сохраняется в истории).
set -euo pipefail

V=/data/kvant/vault.enc
TMPDIR_V=/data/kvant/.tmp

fail() { echo "FAIL: $1" >&2; exit 1; }

require_pass() {
  [ -n "${KVANT_VAULT_PASS:-}" ] || fail "задай KVANT_VAULT_PASS=<парольная фраза> перед запуском"
}

enc() { # enc <in> <out>
  openssl enc -aes-256-cbc -pbkdf2 -iter 300000 -salt -pass env:KVANT_VAULT_PASS -in "$1" -out "$2"
}
dec() { # dec <in> <out>
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 300000 -pass env:KVANT_VAULT_PASS -in "$1" -out "$2" \
    || fail "не расшифровалось — не та парольная фраза или сейф повреждён"
}

mkdir -p /data/kvant
chmod 700 /data/kvant
mkdir -p "$TMPDIR_V"
chmod 700 "$TMPDIR_V"

cmd="${1:-}"
case "$cmd" in
  init)
    require_pass
    [ ! -f "$V" ] || fail "сейф уже существует (переинициализация сотрёт секреты)"
    printf '' | enc /dev/stdin "$V" || fail "не удалось создать сейф"
    chmod 600 "$V"; chown 0:0 "$V"
    echo "OK: сейф создан: $V"
    ;;
  set)
    require_pass
    name="${2:-}"; [ -n "$name" ] || fail "укажи имя: kvant_vault.sh set NAME"
    [ -f "$V" ] || fail "сейф не инициализирован (run init)"
    dec "$V" "$TMPDIR_V/plaintext"
    grep -v "^${name}=" "$TMPDIR_V/plaintext" > "$TMPDIR_V/plaintext.new" || true
    value=$(cat)
    printf '%s=%s\n' "$name" "$value" >> "$TMPDIR_V/plaintext.new"
    mv "$TMPDIR_V/plaintext.new" "$TMPDIR_V/plaintext"
    enc "$TMPDIR_V/plaintext" "$TMPDIR_V/vault.new"
    mv "$TMPDIR_V/vault.new" "$V"
    rm -f "$TMPDIR_V/plaintext"
    chmod 600 "$V"; chown 0:0 "$V"
    echo "OK: секрет '$name' записан"
    ;;
  get)
    require_pass
    name="${2:-}"; [ -n "$name" ] || fail "укажи имя: kvant_vault.sh get NAME"
    [ -f "$V" ] || fail "сейф не инициализирован"
    dec "$V" "$TMPDIR_V/plaintext"
    val=$(grep "^${name}=" "$TMPDIR_V/plaintext" | head -1 | cut -d= -f2-)
    rm -f "$TMPDIR_V/plaintext"
    [ -n "$val" ] || fail "секрета '$name' нет в сейфе"
    echo "$val"
    ;;
  list)
    require_pass
    [ -f "$V" ] || fail "сейф не инициализирован"
    dec "$V" "$TMPDIR_V/plaintext"
    cut -d= -f1 "$TMPDIR_V/plaintext"
    rm -f "$TMPDIR_V/plaintext"
    ;;
  backup)
    require_pass
    src="${2:-}"; dst="${3:-}"
    [ -n "$src" ] && [ -n "$dst" ] || fail "использование: kvant_vault.sh backup SRC DST.enc"
    [ -e "$src" ] || fail "нет источника: $src"
    work="$TMPDIR_V/pack.tgz"
    tar -czf "$work" -C "$(dirname "$src")" "$(basename "$src")"
    enc "$work" "$dst"
    rm -f "$work"
    chmod 600 "$dst"; chown 0:0 "$dst"
    echo "OK: зашифровано в $dst ($(stat -c%s "$dst") байт)"
    ;;
  *)
    echo "команды: init | set NAME | get NAME | list | backup SRC DST"
    exit 1
    ;;
esac
