// W-342 KvantLauncher — native fullscreen WebView shell for KVANT OS.
// Talks to local KVANT web_ui over loopback only (127.0.0.1), token from
// /data/kvant/config/bridge.token at runtime (rule 0.4: no secrets in repo).
package com.kvant.launcher;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Color;
import android.os.BatteryManager;
import android.os.Bundle;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.io.File;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.List;

import org.json.JSONArray;
import org.json.JSONObject;

public class MainActivity extends Activity {

    private WebView web;
    private static final String UI_URL = "file:///android_asset/index.html";
    private static final String TOKEN_FILE = "/data/kvant/config/bridge.token";

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Window w = getWindow();
        w.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        w.getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
        w.setStatusBarColor(Color.TRANSPARENT);
        w.setNavigationBarColor(Color.TRANSPARENT);

        web = new WebView(this);
        web.setBackgroundColor(Color.BLACK);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);
        web.addJavascriptInterface(new Bridge(), "KvantBridge");
        web.setWebViewClient(new WebViewClient() {
            // fail-closed: only loopback + local asset pages
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, String url) {
                return !(url.startsWith("file:///android_asset/")
                        || url.startsWith("http://127.0.0.1"));
            }
        });
        web.loadUrl(UI_URL);
        setContentView(web);
    }

    @Override
    protected void onDestroy() {
        if (web != null) web.destroy();
        super.onDestroy();
    }

    private class Bridge {
        private String token() {
            try {
                byte[] b = Files.readAllBytes(Paths.get(TOKEN_FILE));
                return new String(b).trim();
            } catch (Exception e) {
                return ""; // fail-closed: UI runs in view-only mode
            }
        }

        @JavascriptInterface
        public String getToken() {
            return token();
        }

        /** Installed apps for the drawer (excludes self and system NO-GUI junk). */
        @JavascriptInterface
        public String getApps() {
            try {
                PackageManager pm = getPackageManager();
                Intent q = new Intent(Intent.ACTION_MAIN);
                q.addCategory(Intent.CATEGORY_LAUNCHER);
                List<ResolveInfo> list = pm.queryIntentActivities(q, 0);
                JSONArray arr = new JSONArray();
                for (ResolveInfo ri : list) {
                    String pkg = ri.activityInfo.packageName;
                    if ("com.kvant.launcher".equals(pkg)) continue;
                    JSONObject o = new JSONObject();
                    o.put("pkg", pkg);
                    o.put("label", String.valueOf(ri.loadLabel(pm)));
                    arr.put(o);
                }
                return arr.toString();
            } catch (Exception e) {
                return "[]";
            }
        }

        @JavascriptInterface
        public void launchApp(String pkg) {
            try {
                Intent i = getPackageManager().getLaunchIntentForPackage(pkg);
                if (i != null) {
                    i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(i);
                }
            } catch (Exception ignored) {
            }
        }

        /** Best-effort hardware telemetry for the shell scales. */
        @JavascriptInterface
        public String getDeviceStats() {
            try {
                JSONObject o = new JSONObject();
                String mi = readLine("/proc/meminfo", "MemTotal:");
                String ma = readLine("/proc/meminfo", "MemAvailable:");
                o.put("ram_total_kb", parseKb(mi));
                o.put("ram_avail_kb", parseKb(ma));
                o.put("cpu_load", readCpuLoad());
                o.put("battery", batteryPct());
                o.put("temp_c", readThermal());
                return o.toString();
            } catch (Exception e) {
                return "{}";
            }
        }

        private String readLine(String path, String prefix) {
            try {
                for (String line : Files.readAllLines(Paths.get(path)))
                    if (line.startsWith(prefix)) return line.trim();
            } catch (Exception ignored) {
            }
            return "";
        }

        private long parseKb(String s) {
            try {
                String[] p = s.split("\\s+");
                return Long.parseLong(p[1]);
            } catch (Exception e) {
                return 0L;
            }
        }

        private double readCpuLoad() {
            try {
                String[] a = readLine("/proc/stat", "cpu ").split("\\s+");
                long idle = Long.parseLong(a[4]);
                long total = 0;
                for (int i = 1; i < a.length; i++) total += Long.parseLong(a[i]);
                return (double) (total - idle) / (double) total;
            } catch (Exception e) {
                return 0.0;
            }
        }

        private int batteryPct() {
            try {
                BatteryManager bm = (BatteryManager) getSystemService(BATTERY_SERVICE);
                return bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);
            } catch (Exception e) {
                return 0;
            }
        }

        private double readThermal() {
            try {
                File tz = new File("/sys/class/thermal");
                File[] zones = tz.listFiles();
                if (zones == null) return 0.0;
                double best = 0.0;
                for (File z : zones) {
                    if (!z.getName().startsWith("thermal_zone")) continue;
                    List<String> l = Files.readAllLines(Paths.get(z.getPath() + "/temp"));
                    int mv = Integer.parseInt(l.get(0).trim());
                    if (mv > best) best = mv;
                }
                return best / 1000.0; // milli-degrees -> C
            } catch (Exception e) {
                return 0.0;
            }
        }
    }
}
