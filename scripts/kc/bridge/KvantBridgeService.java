/*
 * KVANT W-340: KvantBridge — привилегированный системный мост (каркас).
 *
 * Архитектура:
 *   main.py (chroot, порт 8080)  --HTTP-->  KvantBridge (priv-app, 127.0.0.1:11440)
 *   Мост слушает ТОЛЬКО 127.0.0.1 — доступ строго внутри устройства.
 *
 * Протокол: по TCP-соединению клиент присылает одну строку JSON,
 * получает одну строку JSON-ответа.
 *   {"op":"health"}
 *   {"op":"exec","cmd":["/system/bin/screencap","-p","/sdcard/kvant.png"]}
 *   {"op":"settings_put","ns":"secure","key":"enabled_accessibility_services","value":"com.kvant.bridge/.KvantAccessibilityService"}
 *   {"op":"input_tap","x":540,"y":1600}
 *   {"op":"input_swipe","x1":100,"y1":1600,"x2":100,"y2":200,"dur":300}
 *   {"op":"screencap","path":"/sdcard/kvant_screen.png"}
 *   {"op":"ui_dump"}
 *   {"op":"accessibility_enable"}
 *   {"op":"audio_record_start","path":"/data/kvant/state/bridge_audio.pcm","ms":5000}
 *   {"op":"audio_record_stop"}
 * Токен: если существует /data/kvant/config/bridge.token, все операции кроме
 * health требуют совпадения первого поля "token". Секретов в коде нет (правило 0.4):
 * значение плейсхолдера CHANGE_ON_PHONE_W335 меняется владельцем на устройстве.
 */
package com.kvant.bridge;

import android.app.Service;
import android.content.Intent;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.IBinder;
import android.provider.Settings;
import android.hardware.input.InputManager;
import android.view.InputEvent;
import android.view.MotionEvent;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.File;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.lang.reflect.Method;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicBoolean;

public class KvantBridgeService extends Service {
    /** Порт моста: 11440 (11435=llama, 11436=embedder, 11437=reranker — заняты Квантом). */
    public static final int BRIDGE_PORT = 11440;
    static final String TOKEN_FILE = "/data/kvant/config/bridge.token";

    private ServerSocket server;
    private Thread acceptThread;
    private final AtomicBoolean running = new AtomicBoolean(false);
    private volatile String expectedToken = "";
    private AudioRecord recorder;
    private Thread recordThread;
    private final AtomicBoolean recording = new AtomicBoolean(false);

    @Override
    public IBinder onBind(Intent intent) { return null; }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (!running.getAndSet(true)) startServer();
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        running.set(false);
        try { if (server != null) server.close(); } catch (Exception ignored) {}
        stopRecording();
        super.onDestroy();
    }

    private void startServer() {
        try {
            expectedToken = readToken();
            server = new ServerSocket();
            server.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), BRIDGE_PORT));
            acceptThread = new Thread(() -> {
                while (running.get()) {
                    try {
                        Socket s = server.accept();
                        handle(s);
                    } catch (Exception e) {
                        if (running.get()) { /* краткий лог в logcat */ }
                    }
                }
            }, "kvant-bridge-accept");
            acceptThread.setDaemon(true);
            acceptThread.start();
        } catch (Exception e) {
            running.set(false);
        }
    }

    /** Правило 0.4: секретов в коде нет — токен читается только с устройства. */
    private static String readToken() {
        try {
            File f = new File(TOKEN_FILE);
            if (!f.canRead()) return "";
            java.io.RandomAccessFile raf = new java.io.RandomAccessFile(f, "r");
            byte[] b = new byte[(int) Math.min(raf.length(), 256)];
            raf.readFully(b); raf.close();
            return new String(b, StandardCharsets.UTF_8).trim();
        } catch (Exception e) { return ""; }
    }

    private void handle(Socket s) {
        Thread t = new Thread(() -> {
            try (BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8));
                 BufferedWriter out = new BufferedWriter(new OutputStreamWriter(s.getOutputStream(), StandardCharsets.UTF_8))) {
                String line = in.readLine();
                JSONObject resp = process(line);
                out.write(resp.toString());
                out.write("\n");
                out.flush();
            } catch (Exception ignored) {
            } finally { try { s.close(); } catch (Exception ignored) {} }
        }, "kvant-bridge-conn");
        t.setDaemon(true);
        t.start();
    }

    private JSONObject process(String raw) {
        JSONObject o;
        try { o = new JSONObject(raw == null ? "{}" : raw); }
        catch (JSONException e) { return err("bad_json"); }

        String op = o.optString("op", "");
        if (!"health".equals(op) && !expectedToken.isEmpty()
                && !expectedToken.equals(o.optString("token", ""))) {
            return err("token_mismatch");
        }
        try {
            switch (op) {
                case "health":
                    return ok().put("bridge", "11440").put("token_required", !expectedToken.isEmpty());
                case "exec":
                    return doExec(o);
                case "settings_put":
                    return doSettingsPut(o);
                case "input_tap":
                    return doInjectPointer(MotionEvent.ACTION_DOWN, o.getInt("x"), o.getInt("y"), 0);
                case "input_swipe":
                    return doSwipe(o);
                case "screencap":
                    return doScreencap(o.optString("path", "/sdcard/kvant_bridge.png"));
                case "ui_dump":
                    return doUiDump();
                case "accessibility_enable":
                    return doAccessibilityEnable();
                case "audio_record_start":
                    return doAudioRecordStart(o);
                case "audio_record_stop":
                    return doAudioRecordStop();
                default:
                    return err("unknown_op");
            }
        } catch (Exception e) {
            return err("op_failed:" + e.getClass().getSimpleName());
        }
    }

    private static JSONObject ok() { return new JSONObject().put("ok", true); }
    private static JSONObject err(String m) { return new JSONObject().put("ok", false).put("error", m); }

    private JSONObject doExec(JSONObject o) throws Exception {
        JSONArray a = o.getJSONArray("cmd");
        String[] cmd = new String[a.length()];
        for (int i = 0; i < a.length(); i++) cmd[i] = a.getString(i);
        Process p = new ProcessBuilder().command(cmd).redirectErrorStream(true).start();
        StringBuilder sb = new StringBuilder();
        try (BufferedReader r = new BufferedReader(new InputStreamReader(p.getInputStream(), StandardCharsets.UTF_8))) {
            String l;
            while ((l = r.readLine()) != null) { sb.append(l); sb.append('\n'); if (sb.length() > 65536) break; }
        }
        p.waitFor();
        return ok().put("exit", p.exitValue()).put("out", sb.toString());
    }

    private JSONObject doSettingsPut(JSONObject o) throws Exception {
        String ns = o.optString("ns", "secure");
        String key = o.getString("key");
        String val = o.optString("value", "");
        int r;
        if ("global".equals(ns)) r = Settings.Global.putInt(getContentResolver(), key, Integer.parseInt(val));
        else if ("system".equals(ns)) r = Settings.System.putInt(getContentResolver(), key, Integer.parseInt(val));
        else { Settings.Secure.putString(getContentResolver(), key, val); r = 1; }
        return ok().put("rows", r);
    }

    /** Инъекция ввода через InputManager (требует INJECT_EVENTS — есть у priv-app). */
    private JSONObject doInjectPointer(int action, int x, int y, long downTime) throws Exception {
        MotionEvent ev = MotionEvent.obtain(downTime, android.os.SystemClock.uptimeMillis(), action, x, y, 0);
        Method m = InputManager.class.getMethod("injectInputEvent", InputEvent.class, int.class);
        Object im = InputManager.class.getMethod("getInstance").invoke(null);
        boolean ok = (Boolean) m.invoke(im, ev, 0);
        return ok ? ok() : err("inject_rejected");
    }

    private JSONObject doSwipe(JSONObject o) throws Exception {
        int x1 = o.getInt("x1"), y1 = o.getInt("y1"), x2 = o.getInt("x2"), y2 = o.getInt("y2");
        long dur = Math.max(100, o.optLong("dur", 300));
        long t = android.os.SystemClock.uptimeMillis();
        MotionEvent down = MotionEvent.obtain(t, t, MotionEvent.ACTION_DOWN, x1, y1, 0);
        MotionEvent move = MotionEvent.obtain(t, t + dur, MotionEvent.ACTION_MOVE, x2, y2, 0);
        MotionEvent up = MotionEvent.obtain(t, t + dur + 50, MotionEvent.ACTION_UP, x2, y2, 0);
        Method m = InputManager.class.getMethod("injectInputEvent", InputEvent.class, int.class);
        Object im = InputManager.class.getMethod("getInstance").invoke(null);
        for (InputEvent ev : new InputEvent[]{down, move, up}) m.invoke(im, ev, 0);
        return ok();
    }

    private JSONObject doScreencap(String path) throws Exception {
        Process p = new ProcessBuilder().command("/system/bin/screencap", "-p", path).redirectErrorStream(true).start();
        p.waitFor();
        return ok().put("exit", p.exitValue()).put("path", path);
    }

    private JSONObject doUiDump() {
        CharSequence text = KvantAccessibilityService.lastWindowText;
        return text == null ? err("accessibility_not_active") : ok().put("window_text", text.toString());
    }

    private JSONObject doAccessibilityEnable() throws Exception {
        Settings.Secure.putString(getContentResolver(),
                Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
                "com.kvant.bridge/.KvantAccessibilityService");
        return ok();
    }

    private static final int SR = 16000;
    private static final int CH = AudioFormat.CHANNEL_IN_MONO;
    private static final int FMT = AudioFormat.ENCODING_PCM_16BIT;

    private JSONObject doAudioRecordStart(JSONObject o) throws Exception {
        if (recording.get()) return err("already_recording");
        int min = AudioRecord.getMinBufferSize(SR, CH, FMT);
        if (min <= 0) return err("audio_min_buffer");
        // CAPTURE_AUDIO_OUTPUT: сначала пробуем перехват вывода, при отказе — микрофон.
        int src = MediaRecorder.AudioSource.REMOTE_SUBMIX;
        AudioRecord ar;
        try { ar = new AudioRecord(src, SR, CH, FMT, min * 4); }
        catch (Exception e) { ar = new AudioRecord(MediaRecorder.AudioSource.MIC, SR, CH, FMT, min * 4); }
        if (ar.getState() != AudioRecord.STATE_INITIALIZED) return err("audio_init_fail");
        String path = o.optString("path", "/data/kvant/state/bridge_audio.pcm");
        long ms = Math.max(100, o.optLong("ms", 5000));
        recorder = ar; recording.set(true);
        recordThread = new Thread(() -> {
            try (java.io.FileOutputStream fo = new java.io.FileOutputStream(path)) {
                byte[] buf = new byte[4096];
                long deadline = System.currentTimeMillis() + ms;
                ar.startRecording();
                while (recording.get() && System.currentTimeMillis() < deadline) {
                    int n = ar.read(buf, 0, buf.length);
                    if (n > 0) fo.write(buf, 0, n);
                }
                ar.stop();
            } catch (Exception ignored) {
            } finally { ar.release(); recording.set(false); }
        }, "kvant-bridge-audio");
        recordThread.setDaemon(true);
        recordThread.start();
        return ok().put("path", path).put("ms", ms);
    }

    private void stopRecording() {
        recording.set(false);
        try { if (recorder != null) recorder.release(); } catch (Exception ignored) {}
    }

    private JSONObject doAudioRecordStop() {
        if (!recording.get()) return err("not_recording");
        recording.set(false);
        return ok();
    }
}
