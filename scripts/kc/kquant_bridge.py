#!/usr/bin/env python3
"""K-D-bridge (W-339 draft): локальный мост управления Android для KVANT OS.

127.0.0.1:11440 — строго localhost (bind на loopback). Каждый запрос проверяет
заголовок X-KVANT-Token. Токен создаётся на телефоне при первом старте моста и
хранится в $KVANT_BASE_DIR/config/bridge.token (chmod 600). В коде/образе
секретов нет (правило 0.4; плейсхолдер CHANGE_ON_PHONE_W335 не используется).

Действия выполняются ТОЛЬКО через kquant_actions.sh (единый whitelist-гейт W-337).
API:
  GET  /health -> {"ok": true, "bridge": 11440}
  POST /act    {"action": "ui.tap", "args": [540, 1200]}
       header: X-KVANT-Token: <token>
Запуск (root): nohup /data/data/com.termux/files/usr/bin/python3 kquant_bridge.py
"""
import json
import os
import secrets
import subprocess
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer

# r19-аудит: дефолт 11440 (было 11438) — согласовано с kvant.prop (kvant.bridge.port).
PORT = int(os.environ.get("KVANT_BRIDGE_PORT", "11440"))
BASE_DIR = os.environ.get("KVANT_BASE_DIR", "/data/kvant")
TOKEN_FILE = os.environ.get(
    "KVANT_BRIDGE_TOKEN_FILE", os.path.join(BASE_DIR, "config", "bridge.token"))
ACTIONS = os.environ.get(
    "KVANT_ACTIONS_SH", "/data/adb/modules/kvant_boot_layer/kquant_actions.sh")


def load_or_create_token():
    """Читает токен; если файла нет — создаёт новый на месте (на телефоне)."""
    try:
        tok = open(TOKEN_FILE, encoding="utf-8").read().strip()
        if tok and not tok.startswith("CHANGE_ON_PHONE"):
            return tok
    except OSError:
        pass
    tok = secrets.token_hex(32)
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    return tok


TOKEN = load_or_create_token()


class Bridge(BaseHTTPRequestHandler):
    server_version = "KvantBridge/1.0"

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"ok": True, "bridge": PORT, "kvant": True})
        else:
            self._json(404, {"ok": False, "error": "not-found"})

    def do_POST(self):
        if self.path != "/act":
            return self._json(404, {"ok": False, "error": "not-found"})
        hdr = self.headers.get("X-KVANT-Token", "")
        if not (hdr and compare_digest(hdr, TOKEN)):
            return self._json(403, {"ok": False, "error": "bad-token"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._json(400, {"ok": False, "error": "bad-json"})
        action = str(req.get("action", ""))
        args = [str(a) for a in (req.get("args") or [])]
        try:
            cp = subprocess.run(
                ["sh", ACTIONS, action, *args],
                capture_output=True, text=True, timeout=20)
            self._json(200, {
                "ok": cp.returncode == 0, "rc": cp.returncode,
                "stdout": (cp.stdout or "")[-4000:],
                "stderr": (cp.stderr or "")[-2000:]})
        except subprocess.TimeoutExpired:
            self._json(504, {"ok": False, "error": "timeout"})

    def log_message(self, fmt, *args):
        pass  # аудит действий уже пишется в actions.log


if __name__ == "__main__":
    srv = HTTPServer(("127.0.0.1", PORT), Bridge)
    print(f"kvant-bridge listening on 127.0.0.1:{PORT}", flush=True)
    srv.serve_forever()
