// W-342 KvantOverlay — floating KVANT status bubble (Eta/Dynamic-Island style).
// Shows KVANT's current thought/action state while the bridge (11438) drives the
// screen, with an emergency STOP. Loopback-only + token from bridge.token.
package com.kvant.overlay;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.file.Files;
import java.nio.file.Paths;

public class KvantOverlayService extends Service {

    private static final String BRIDGE = "http://127.0.0.1:11438";
    private static final String TOKEN_FILE = "/data/kvant/config/bridge.token";
    private static final String CH = "kvant_overlay";

    private WindowManager wm;
    private View panel;
    private TextView status;
    private HandlerThread worker;
    private Handler handler;
    private boolean poll = true;

    @Override
    public IBinder onBind(Intent i) { return null; }

    @Override
    public void onCreate() {
        super.onCreate();
        wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        worker = new HandlerThread("kvant-overlay-poll");
        worker.start();
        handler = new Handler(worker.getLooper());

        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CH, "KvantOverlay",
                NotificationManager.IMPORTANCE_MIN));
        Notification n = new Notification.Builder(this, CH)
                .setContentText("KVANT overlay активен")
                .build();
        startForeground(342, n);

        panel = buildPanel();
        wm.addView(panel, params());
        pollStatus();
    }

    private WindowManager.LayoutParams params() {
        int type = WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY;
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.WRAP_CONTENT,
                type,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.CENTER_HORIZONTAL;
        return lp;
    }

    private View buildPanel() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(28, 20, 28, 24);
        box.setElevation(14f);
        box.setBackground(shape());
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        TextView tag = new TextView(this);
        tag.setText("KVANT");
        tag.setTextColor(Color.parseColor("#FFB000"));
        tag.setTextSize(11);
        row.addView(tag);
        View space = new View(this);
        space.setLayoutParams(new LinearLayout.LayoutParams(0, 1, 1f));
        row.addView(space);
        Button stop = new Button(this);
        stop.setText("СТОП");
        stop.setTextSize(11);
        stop.setAllCaps(false);
        stop.setTextColor(Color.parseColor("#FFB000"));
        stop.setBackgroundColor(Color.TRANSPARENT);
        stop.setOnClickListener(v -> new Thread(() -> post(BRIDGE + "/action/stop", "{}")).start());
        row.addView(stop);
        box.addView(row);
        status = new TextView(this);
        status.setTextColor(Color.parseColor("#E8E2D4"));
        status.setTextSize(13);
        status.setPadding(0, 12, 0, 0);
        box.addView(status);
        // drag handle: tap header collapses/expands content
        View grip = new View(this);
        grip.setLayoutParams(new LinearLayout.LayoutParams(64, 4));
        LinearLayout.LayoutParams gl = (LinearLayout.LayoutParams) grip.getLayoutParams();
        gl.topMargin = 10; gl.gravity = Gravity.CENTER_HORIZONTAL;
        grip.setBackgroundColor(Color.parseColor("#926400"));
        box.addView(grip);
        row.setOnClickListener(v -> status.setVisibility(
                status.getVisibility() == View.VISIBLE ? View.GONE : View.VISIBLE));
        return box;
    }

    private android.graphics.drawable.Drawable shape() {
        android.graphics.drawable.GradientDrawable g =
                new android.graphics.drawable.GradientDrawable();
        g.setColor(Color.argb(216, 0, 0, 0));
        g.setCornerRadius(36f);
        g.setStroke(1, Color.parseColor("#926400"));
        return g;
    }

    private void pollStatus() {
        handler.post(new Runnable() {
            @Override public void run() {
                String body = get(BRIDGE + "/status");
                final String txt;
                if (body == null) txt = "мост недоступен";
                else {
                    String action = json(body, "action");
                    txt = (action == null || action.isEmpty()) ? "наблюдение" : action;
                }
                runOnUiThread(() -> status.setText(txt));
                if (poll) handler.postDelayed(this, 1500);
            }
        });
    }

    private void runOnUiThread(Runnable r) {
        new Handler(getMainLooper()).post(r);
    }

    private static String json(String s, String key) {
        int i = s.indexOf("\"" + key + "\"");
        if (i < 0) return null;
        int a = s.indexOf('"', i + key.length() + 3);
        if (a < 0) return null;
        int b = s.indexOf('"', a + 1);
        return b < 0 ? null : s.substring(a + 1, b);
    }

    private String token() {
        try { return new String(Files.readAllBytes(Paths.get(TOKEN_FILE))).trim(); }
        catch (Exception e) { return ""; }
    }

    private String get(String url) {
        return request(url, "GET", null);
    }

    private void post(String url, String body) {
        request(url, "POST", body);
    }

    private String request(String url, String method, String body) {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
            c.setConnectTimeout(1200);
            c.setReadTimeout(1500);
            c.setRequestMethod(method);
            String tok = token();
            if (!tok.isEmpty()) c.setRequestProperty("X-KVANT-Token", tok);
            if (body != null) {
                c.setDoOutput(true);
                try (OutputStream os = c.getOutputStream()) {
                    os.write(body.getBytes("UTF-8"));
                }
            }
            int code = c.getResponseCode();
            if (code != 200) return null;
            byte[] b = c.getInputStream().readAllBytes();
            return new String(b, "UTF-8");
        } catch (Exception e) {
            return null;
        }
    }

    @Override
    public int onStartCommand(Intent i, int flags, int id) {
        return Service.START_STICKY;
    }

    @Override
    public void onDestroy() {
        poll = false;
        if (panel != null) try { wm.removeView(panel); } catch (Exception ignored) {}
        if (worker != null) worker.quitSafely();
        super.onDestroy();
    }
}
