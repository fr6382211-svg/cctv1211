"""Builder APK Android Standalone CCTV Satpam v10 (100% Berdiri Sendiri — Tanpa Vercel).
Membangun aplikasi Android native dari nol di v10/android_app/:
- AppPrefs.java     : Dual-Link (Direct LAN + Direct Cloudflare Tunnel/Tailscale) & sesi JWT
- LanScanner.java   : Pemindai Wi-Fi LAN 32-thread native (otomatis temukan server CCTV di Wi-Fi)
- MainActivity.java : WebView Standalone (https://app.cctvsatpam.local/), WebRTC, PiP, Sirine Alarm
- AlertService.java : Layanan latar belakang pemantau kejadian langsung ke LAN/Tunnel (tanpa Vercel)
- Aset lengkap      : Svelte 5 + TypeScript + Tailwind CSS + ikon HD + audio sirine alarm bawaan"""
from __future__ import annotations

import math
import pathlib
import re
import shutil
import struct
import subprocess
import tempfile
import wave
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
V10_DIR = ROOT / "v10"
DIST_DIR = V10_DIR / "frontend" / "dist"
OUT_APK = V10_DIR / "CCTV-Satpam-v10-Standalone.apk"

SDK = pathlib.Path.home() / "AppData" / "Local" / "Android" / "Sdk"
BUILD_TOOLS = SDK / "build-tools" / "35.0.0"
ANDROID_JAR = SDK / "platforms" / "android-35" / "android.jar"
JBR_BIN = pathlib.Path(r"C:\Program Files\Android\Android Studio\jbr\bin")
JAVA = str(JBR_BIN / "java.exe")
JAVAC = str(JBR_BIN / "javac.exe")
KEYTOOL = str(JBR_BIN / "keytool.exe")
AAPT2 = str(BUILD_TOOLS / "aapt2.exe")
D8_JAR = str(BUILD_TOOLS / "lib" / "d8.jar")
ZIPALIGN = str(BUILD_TOOLS / "zipalign.exe")
APKSIGNER_JAR = str(BUILD_TOOLS / "lib" / "apksigner.jar")
KEYSTORE = pathlib.Path(r"C:\Users\ASUS\.gemini\antigravity\brain\fe8cb24e-5d41-4c47-947d-f9b63228355e\scratch\v10_standalone.jks")

MANIFEST_XML = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="id.cctvsatpam.v10"
    android:versionCode="19"
    android:versionName="14.0-Standalone">

    <uses-sdk android:minSdkVersion="24" android:targetSdkVersion="35" />
    <uses-permission android:name="android.permission.INTERNET" />
    <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />
    <uses-permission android:name="android.permission.ACCESS_WIFI_STATE" />
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_DATA_SYNC" />
    <uses-permission android:name="android.permission.VIBRATE" />
    <uses-permission android:name="android.permission.WAKE_LOCK" />
    <uses-permission android:name="android.permission.RECORD_AUDIO" />
    <uses-permission android:name="android.permission.MODIFY_AUDIO_SETTINGS" />

    <application
        android:label="CCTV Satpam v12"
        android:icon="@mipmap/ic_launcher"
        android:usesCleartextTraffic="true"
        android:hardwareAccelerated="true"
        android:allowBackup="false"
        android:theme="@android:style/Theme.Material.NoActionBar">

        <activity
            android:name=".MainActivity"
            android:exported="true"
            android:launchMode="singleTop"
            android:supportsPictureInPicture="true"
            android:configChanges="orientation|screenSize|smallestScreenSize|screenLayout|keyboardHidden">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>

        <service
            android:name=".AlertService"
            android:exported="false"
            android:foregroundServiceType="dataSync" />
    </application>
</manifest>
"""

APP_PREFS_JAVA = r"""package id.cctvsatpam.v10;

import android.content.Context;
import android.content.SharedPreferences;

public final class AppPrefs {
    private static final String NAME = "cctv_v10_standalone";
    public static final String DEFAULT_LAN = "http://192.168.1.11:8000";

    private static SharedPreferences sp(Context c) {
        return c.getSharedPreferences(NAME, Context.MODE_PRIVATE);
    }

    public static String getLanUrl(Context c) {
        String u = sp(c).getString("lan_url", DEFAULT_LAN);
        return (u == null || u.trim().isEmpty()) ? DEFAULT_LAN : u.trim();
    }

    public static String getRemoteUrl(Context c) {
        String u = sp(c).getString("remote_url", "");
        return u == null ? "" : u.trim();
    }

    public static void setDualUrls(Context c, String lan, String remote) {
        sp(c).edit()
            .putString("lan_url", (lan == null || lan.trim().isEmpty()) ? DEFAULT_LAN : lan.trim())
            .putString("remote_url", remote == null ? "" : remote.trim())
            .apply();
    }

    public static String getActiveUrl(Context c) {
        String u = sp(c).getString("active_url", "");
        return (u == null || u.trim().isEmpty()) ? getLanUrl(c) : u.trim();
    }

    public static void setActiveUrl(Context c, String url) {
        if (url != null && !url.trim().isEmpty()) {
            sp(c).edit().putString("active_url", url.trim()).apply();
        }
    }

    public static String getToken(Context c) { return sp(c).getString("token", ""); }
    public static String getRefreshToken(Context c) { return sp(c).getString("refresh", ""); }
    public static String getEmail(Context c) { return sp(c).getString("email", ""); }
    public static String getRole(Context c) { return sp(c).getString("role", "viewer"); }

    public static void setSession(Context c, String tok, String ref, String email, String role) {
        sp(c).edit()
            .putString("token", tok == null ? "" : tok)
            .putString("refresh", ref == null ? "" : ref)
            .putString("email", email == null ? "" : email)
            .putString("role", "admin".equals(role) ? "admin" : "viewer")
            .apply();
    }

    public static void clearSession(Context c) {
        sp(c).edit().remove("token").remove("refresh").remove("email").remove("role").apply();
    }
}
"""

LAN_SCANNER_JAVA = r"""package id.cctvsatpam.v10;

import android.content.Context;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URL;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

public final class LanScanner {
    public static String getWifiPrefix(Context ctx) {
        try {
            WifiManager wm = (WifiManager) ctx.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wm != null) {
                WifiInfo wi = wm.getConnectionInfo();
                int ip = wi != null ? wi.getIpAddress() : 0;
                if (ip != 0) {
                    return (ip & 0xff) + "." + ((ip >> 8) & 0xff) + "." + ((ip >> 16) & 0xff);
                }
            }
        } catch (Throwable ignored) {}
        return "192.168.1";
    }

    public static List<String> scanServers(Context ctx, int port) {
        final String prefix = getWifiPrefix(ctx);
        final List<String> found = Collections.synchronizedList(new ArrayList<>());
        ExecutorService pool = Executors.newFixedThreadPool(32);
        for (int i = 1; i <= 254; i++) {
            final String ip = prefix + "." + i;
            pool.execute(() -> {
                try (Socket s = new Socket()) {
                    s.connect(new InetSocketAddress(ip, port), 300);
                    URL u = new URL("http://" + ip + ":" + port + "/api/app-version");
                    HttpURLConnection con = (HttpURLConnection) u.openConnection();
                    con.setConnectTimeout(600);
                    con.setReadTimeout(600);
                    if (con.getResponseCode() == 200) {
                        try (BufferedReader br = new BufferedReader(new InputStreamReader(con.getInputStream()))) {
                            String line = br.readLine();
                            if (line != null && line.contains("version")) {
                                found.add("http://" + ip + ":" + port);
                            }
                        }
                    }
                    con.disconnect();
                } catch (Throwable ignored) {}
            });
        }
        pool.shutdown();
        try { pool.awaitTermination(5, TimeUnit.SECONDS); } catch (InterruptedException ignored) {}
        return found;
    }
}
"""

ALERT_SERVICE_JAVA = r"""package id.cctvsatpam.v10;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.os.Build;
import android.os.IBinder;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;

public class AlertService extends Service {
    private static final String CH_FG = "cctv_v10_fg";
    private static final String CH_ALERT = "cctv_v10_alert";
    public static final String ACTION_STOP_SIREN = "id.cctvsatpam.v10.STOP_SIREN";
    private volatile boolean running = false;
    private volatile boolean localStoppedForSession = false;
    private String lastUid = "";
    private MediaPlayer sirenPlayer;

    @Override
    public void onCreate() {
        super.onCreate();
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm != null) {
                nm.createNotificationChannel(new NotificationChannel(CH_FG, "Layanan CCTV Satpam", NotificationManager.IMPORTANCE_LOW));
                nm.createNotificationChannel(new NotificationChannel(CH_ALERT, "Sirine & Peringatan Darurat", NotificationManager.IMPORTANCE_HIGH));
            }
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP_SIREN.equals(intent.getAction())) {
            stopSirenLoop();
            localStoppedForSession = true;
            new Thread(this::postStopSirenToServer, "v14-stop-siren").start();
            return START_STICKY;
        }
        try {
            Notification.Builder b = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CH_FG)
                : new Notification.Builder(this);
            PendingIntent pi = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                Build.VERSION.SDK_INT >= 23 ? PendingIntent.FLAG_IMMUTABLE : 0);
            Notification n = b.setContentTitle("CCTV Satpam v14 Aktif")
                .setContentText("Pemantau langsung & Sirine Darurat siap")
                .setSmallIcon(android.R.drawable.ic_menu_camera)
                .setContentIntent(pi)
                .build();
            startForeground(101, n);
        } catch (Throwable t) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!running) {
            running = true;
            new Thread(this::pollLoop, "v14-alert-poll").start();
        }
        return START_STICKY;
    }

    private void startSirenLoop() {
        try {
            if (sirenPlayer != null && sirenPlayer.isPlaying()) return;
            stopSirenLoop();
            sirenPlayer = MediaPlayer.create(this, R.raw.siren);
            if (sirenPlayer != null) {
                if (Build.VERSION.SDK_INT >= 21) {
                    sirenPlayer.setAudioAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ALARM)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build());
                }
                sirenPlayer.setLooping(true);
                sirenPlayer.setVolume(1.0f, 1.0f);
                sirenPlayer.start();
            }
        } catch (Throwable ignored) {}
    }

    private void stopSirenLoop() {
        try {
            if (sirenPlayer != null) {
                if (sirenPlayer.isPlaying()) sirenPlayer.stop();
                sirenPlayer.release();
                sirenPlayer = null;
            }
        } catch (Throwable ignored) {}
    }

    private void postStopSirenToServer() {
        String tok = AppPrefs.getToken(this);
        if (tok == null || tok.isEmpty()) return;
        String base = AppPrefs.getActiveUrl(this);
        if (!postEmpty(base + "/api/siren/stop", tok)) {
            String alt = base.equals(AppPrefs.getLanUrl(this)) ? AppPrefs.getRemoteUrl(this) : AppPrefs.getLanUrl(this);
            if (!alt.isEmpty()) postEmpty(alt + "/api/siren/stop", tok);
        }
    }

    private boolean postEmpty(String fullUrl, String tok) {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(fullUrl).openConnection();
            c.setRequestMethod("POST");
            c.setConnectTimeout(4000);
            c.setReadTimeout(4000);
            c.setRequestProperty("Authorization", "Bearer " + tok);
            int code = c.getResponseCode();
            c.disconnect();
            return code >= 200 && code < 300;
        } catch (Throwable ignored) { return false; }
    }

    private void pollLoop() {
        while (running) {
            try {
                String tok = AppPrefs.getToken(this);
                if (tok != null && !tok.isEmpty()) {
                    String base = AppPrefs.getActiveUrl(this);
                    String stBody = fetchGet(base + "/api/siren/status", tok);
                    if (stBody == null) {
                        String alt = base.equals(AppPrefs.getLanUrl(this)) ? AppPrefs.getRemoteUrl(this) : AppPrefs.getLanUrl(this);
                        if (!alt.isEmpty()) stBody = fetchGet(alt + "/api/siren/status", tok);
                    }
                    if (stBody != null) {
                        boolean active = stBody.contains("\"siren_active\":true") || stBody.contains("\"active\":true");
                        if (active) {
                            if (!localStoppedForSession) {
                                startSirenLoop();
                                pushSirenAlert("🚨 ALARM SIRINE DARURAT!", "Tap MATIKAN SIRINE setelah aman.");
                            }
                        } else {
                            localStoppedForSession = false;
                            stopSirenLoop();
                        }
                    }

                    String body = fetchGet(base + "/api/events?limit=1&suspicious_only=true", tok);
                    if (body == null) {
                        String alt = base.equals(AppPrefs.getLanUrl(this)) ? AppPrefs.getRemoteUrl(this) : AppPrefs.getLanUrl(this);
                        if (!alt.isEmpty()) body = fetchGet(alt + "/api/events?limit=1&suspicious_only=true", tok);
                    }
                    if (body != null && body.contains("\"suspicious\":true")) {
                        int idx = body.indexOf("\"uid\":\"");
                        if (idx > 0) {
                            int end = body.indexOf("\"", idx + 7);
                            String uid = end > idx ? body.substring(idx + 7, end) : "";
                            if (!uid.isEmpty() && !uid.equals(lastUid)) {
                                lastUid = uid;
                                pushAlert("Aktivitas Mencurigakan Terdeteksi!", "Buka CCTV Satpam v14 untuk memantau live & audio 2-arah.");
                            }
                        }
                    }
                }
            } catch (Throwable ignored) {}
            try { Thread.sleep(5000); } catch (InterruptedException ignored) { break; }
        }
    }

    private String fetchGet(String fullUrl, String tok) {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(fullUrl).openConnection();
            c.setConnectTimeout(3500);
            c.setReadTimeout(3500);
            c.setRequestProperty("Authorization", "Bearer " + tok);
            if (c.getResponseCode() == 200) {
                try (BufferedReader br = new BufferedReader(new InputStreamReader(c.getInputStream()))) {
                    StringBuilder sb = new StringBuilder();
                    String ln;
                    while ((ln = br.readLine()) != null) sb.append(ln);
                    return sb.toString();
                }
            }
            c.disconnect();
        } catch (Throwable ignored) {}
        return null;
    }

    private void pushSirenAlert(String title, String text) {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (nm == null) return;
        int flag = Build.VERSION.SDK_INT >= 23 ? PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT : PendingIntent.FLAG_UPDATE_CURRENT;
        PendingIntent openPi = PendingIntent.getActivity(this, 10, new Intent(this, MainActivity.class), flag);
        Intent stopInt = new Intent(this, AlertService.class).setAction(ACTION_STOP_SIREN);
        PendingIntent stopPi = PendingIntent.getService(this, 11, stopInt, flag);
        Notification.Builder b = Build.VERSION.SDK_INT >= 26
            ? new Notification.Builder(this, CH_ALERT)
            : new Notification.Builder(this);
        b.setContentTitle(title).setContentText(text)
            .setSmallIcon(android.R.drawable.ic_dialog_alert)
            .setOngoing(true)
            .setContentIntent(openPi)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "MATIKAN SIRINE", stopPi);
        nm.notify(203, b.build());
    }

    private void pushAlert(String title, String text) {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (nm == null) return;
        PendingIntent pi = PendingIntent.getActivity(this, 1, new Intent(this, MainActivity.class),
            Build.VERSION.SDK_INT >= 23 ? PendingIntent.FLAG_IMMUTABLE : 0);
        Notification.Builder b = Build.VERSION.SDK_INT >= 26
            ? new Notification.Builder(this, CH_ALERT)
            : new Notification.Builder(this);
        nm.notify(202, b.setContentTitle(title).setContentText(text)
            .setSmallIcon(android.R.drawable.ic_dialog_alert).setAutoCancel(true).setContentIntent(pi).build());
    }

    @Override public void onDestroy() { running = false; stopSirenLoop(); super.onDestroy(); }
    @Override public IBinder onBind(Intent intent) { return null; }
}
"""

MAIN_ACTIVITY_JAVA = r"""package id.cctvsatpam.v10;

import android.Manifest;
import android.app.Activity;
import android.app.PictureInPictureParams;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.AssetManager;
import android.graphics.Insets;
import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.MediaPlayer;
import android.os.Build;
import android.os.Bundle;
import android.util.Rational;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import java.io.InputStream;
import java.util.List;

public class MainActivity extends Activity {
    private static final String LOCAL_ORIGIN = "https://app.cctvsatpam.local";
    private static final int REQ_MIC_CODE = 1001;
    private WebView webView;
    private PermissionRequest pendingPermissionReq;
    private MediaPlayer alarmPlayer;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setVolumeControlStream(AudioManager.STREAM_MUSIC);
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFF060911);
        webView = new WebView(this);
        root.addView(webView, new FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets sb = insets.getInsets(
                    WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout()
                    | WindowInsets.Type.ime()
                );
                v.setPadding(sb.left, sb.top, sb.right, sb.bottom);
                return WindowInsets.CONSUMED;
            } else {
                v.setPadding(
                    insets.getSystemWindowInsetLeft(),
                    insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(),
                    insets.getSystemWindowInsetBottom()
                );
                return insets.consumeSystemWindowInsets();
            }
        });
        setContentView(root);
        root.requestApplyInsets();

        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController wic = getWindow().getInsetsController();
            if (wic != null) {
                wic.setSystemBarsAppearance(0,
                    WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS);
            }
        }
        if (Build.VERSION.SDK_INT >= 21) {
            getWindow().setStatusBarColor(0xFF060911);
            getWindow().setNavigationBarColor(0xFF060911);
        }

        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setDatabaseEnabled(true);
        ws.setMediaPlaybackRequiresUserGesture(false);
        ws.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        ws.setAllowFileAccess(false);

        webView.addJavascriptInterface(new Bridge(), "AndroidBridge");
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(PermissionRequest request) {
                runOnUiThread(() -> {
                    boolean wantsMic = false;
                    for (String res : request.getResources()) {
                        if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(res)) {
                            wantsMic = true;
                            break;
                        }
                    }
                    if (wantsMic && Build.VERSION.SDK_INT >= 23
                        && checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                        pendingPermissionReq = request;
                        requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_MIC_CODE);
                        return;
                    }
                    request.grant(request.getResources());
                });
            }
        });
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
                String url = req.getUrl().toString();
                if (url.startsWith(LOCAL_ORIGIN)) {
                    try {
                        AssetManager am = getAssets();
                        InputStream is = am.open("app.html");
                        return new WebResourceResponse("text/html", "UTF-8", is);
                    } catch (Throwable ignored) {}
                }
                return super.shouldInterceptRequest(view, req);
            }
        });

        webView.loadUrl(LOCAL_ORIGIN + "/");
        try {
            Intent svc = new Intent(this, AlertService.class);
            if (Build.VERSION.SDK_INT >= 26) startForegroundService(svc);
            else startService(svc);
        } catch (Throwable ignored) {}
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_MIC_CODE && pendingPermissionReq != null) {
            PermissionRequest req = pendingPermissionReq;
            pendingPermissionReq = null;
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                req.grant(req.getResources());
            } else {
                req.deny();
            }
        }
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) webView.goBack();
        else super.onBackPressed();
    }

    public class Bridge {
        @JavascriptInterface public String getApiBase() { return AppPrefs.getActiveUrl(MainActivity.this); }
        @JavascriptInterface public void setActiveApiBase(String url) { AppPrefs.setActiveUrl(MainActivity.this, url); }
        @JavascriptInterface public String getLanUrl() { return AppPrefs.getLanUrl(MainActivity.this); }
        @JavascriptInterface public String getRemoteUrl() { return AppPrefs.getRemoteUrl(MainActivity.this); }
        @JavascriptInterface public void setDualUrls(String lan, String rem) {
            AppPrefs.setDualUrls(MainActivity.this, lan, rem);
            String cur = AppPrefs.getActiveUrl(MainActivity.this);
            String cleanLan = AppPrefs.getLanUrl(MainActivity.this);
            String cleanRem = AppPrefs.getRemoteUrl(MainActivity.this);
            if (cur == null || cur.isEmpty() || (!cur.equals(cleanLan) && !cur.equals(cleanRem))) {
                AppPrefs.setActiveUrl(MainActivity.this, cleanLan);
            }
        }
        @JavascriptInterface public String scanLanServers() {
            List<String> list = LanScanner.scanServers(MainActivity.this, 8000);
            StringBuilder sb = new StringBuilder("[");
            for (int i = 0; i < list.size(); i++) {
                if (i > 0) sb.append(",");
                sb.append("\"").append(list.get(i)).append("\"");
            }
            sb.append("]");
            return sb.toString();
        }
        @JavascriptInterface public String getAuthToken() { return AppPrefs.getToken(MainActivity.this); }
        @JavascriptInterface public String getRefreshToken() { return AppPrefs.getRefreshToken(MainActivity.this); }
        @JavascriptInterface public void setAuthSession(String t, String r, String e, String role) {
            AppPrefs.setSession(MainActivity.this, t, r, e, role);
        }
        @JavascriptInterface public void clearAuthSession() { AppPrefs.clearSession(MainActivity.this); }
        @JavascriptInterface public void enterPiP() {
            if (Build.VERSION.SDK_INT >= 26) {
                runOnUiThread(() -> {
                    try {
                        enterPictureInPictureMode(new PictureInPictureParams.Builder()
                            .setAspectRatio(new Rational(16, 9)).build());
                    } catch (Throwable ignored) {}
                });
            }
        }
        @JavascriptInterface public void playAlarmSound() {
            playAlarmLoop();
        }
        @JavascriptInterface public void playAlarmLoop() {
            runOnUiThread(() -> {
                try {
                    if (alarmPlayer != null && alarmPlayer.isPlaying()) return;
                    stopAlarmInternal();
                    alarmPlayer = MediaPlayer.create(MainActivity.this, R.raw.siren);
                    if (alarmPlayer != null) {
                        if (Build.VERSION.SDK_INT >= 21) {
                            alarmPlayer.setAudioAttributes(new AudioAttributes.Builder()
                                .setUsage(AudioAttributes.USAGE_ALARM)
                                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                                .build());
                        }
                        alarmPlayer.setLooping(true);
                        alarmPlayer.setVolume(1.0f, 1.0f);
                        alarmPlayer.start();
                    }
                } catch (Throwable ignored) {}
            });
        }
        @JavascriptInterface public void stopAlarmSound() {
            runOnUiThread(() -> stopAlarmInternal());
        }
        @JavascriptInterface public boolean isAlarmPlaying() {
            try { return alarmPlayer != null && alarmPlayer.isPlaying(); }
            catch (Throwable ignored) { return false; }
        }
        private void stopAlarmInternal() {
            try {
                if (alarmPlayer != null) {
                    if (alarmPlayer.isPlaying()) alarmPlayer.stop();
                    alarmPlayer.release();
                    alarmPlayer = null;
                }
            } catch (Throwable ignored) {}
        }
        @JavascriptInterface public boolean hasMicPermission() {
            if (Build.VERSION.SDK_INT < 23) return true;
            return checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
        }
        @JavascriptInterface public void requestMicPermission() {
            if (Build.VERSION.SDK_INT >= 23
                && checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                runOnUiThread(() -> requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_MIC_CODE));
            }
        }
        @JavascriptInterface public String getAppInfo() {
            return "{\"version\":\"14.0-Standalone\",\"vercel\":false,\"standalone\":true}";
        }
    }
}
"""


def _make_png(size: int) -> bytes:
    """Buat ikon HD PNG pelindung CCTV (emerald glow di latar gelap) murni Python stdlib."""
    import zlib
    rows = []
    cx = cy = size / 2.0
    r_outer = size * 0.44
    r_inner = size * 0.18
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            dx, dy = x - cx, y - cy
            d = math.hypot(dx, dy)
            if d <= r_inner:
                row.extend((16, 185, 129, 255))
            elif d <= r_outer:
                row.extend((15, 23, 42, 255))
            else:
                row.extend((6, 9, 17, 255))
        rows.append(bytes(row))
    raw = b"".join(rows)
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def _make_siren_wav(out_path: pathlib.Path, seconds: float = 2.5, rate: int = 22050):
    """Hasilkan audio sirine alarm darurat bawaan (PCM WAV) di res/raw/siren.wav."""
    n = int(seconds * rate)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = bytearray()
        for i in range(n):
            t = i / rate
            freq = 680.0 + 340.0 * math.sin(2.0 * math.pi * 2.2 * t)
            val = int(24000 * math.sin(2.0 * math.pi * freq * t))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


def _make_standalone_html() -> str:
    html = (DIST_DIR / "index.html").read_text(encoding="utf-8")
    css = next((DIST_DIR / "assets").glob("*.css")).read_text(encoding="utf-8")
    js = next((DIST_DIR / "assets").glob("*.js")).read_text(encoding="utf-8")
    html = re.sub(r'<link[^>]+rel="stylesheet"[^>]*>', lambda _: f"<style>{css}</style>", html)
    html = re.sub(r'<script[^>]+type="module"[^>]*></script>', lambda _: f'<script type="module">{js}</script>', html)
    return html


def run(cmd: list[str]):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"Command failed ({p.returncode}): {' '.join(cmd)}\n{p.stdout}\n{p.stderr}")
    return p.stdout


def build():
    standalone_html = _make_standalone_html()
    with tempfile.TemporaryDirectory(prefix="cctv_v10_apk_") as td:
        tmp = pathlib.Path(td)
        res = tmp / "res"
        assets = tmp / "assets"
        src = tmp / "src" / "id" / "cctvsatpam" / "v10"
        gen = tmp / "gen"
        cls = tmp / "classes"
        dex = tmp / "dex"
        for d in (res / "mipmap-hdpi", res / "mipmap-xhdpi", res / "mipmap-xxhdpi", res / "mipmap-xxxhdpi", res / "raw", assets, src, gen, cls, dex):
            d.mkdir(parents=True, exist_ok=True)

        # Write resources & bundled Svelte 5 UI
        (res / "mipmap-hdpi" / "ic_launcher.png").write_bytes(_make_png(72))
        (res / "mipmap-xhdpi" / "ic_launcher.png").write_bytes(_make_png(96))
        (res / "mipmap-xxhdpi" / "ic_launcher.png").write_bytes(_make_png(144))
        (res / "mipmap-xxxhdpi" / "ic_launcher.png").write_bytes(_make_png(192))
        custom_siren = V10_DIR / "backend" / "assets" / "siren_custom.mp3"
        if custom_siren.is_file():
            shutil.copy2(custom_siren, res / "raw" / "siren.mp3")
        else:
            _make_siren_wav(res / "raw" / "siren.wav")
        (assets / "app.html").write_text(standalone_html, encoding="utf-8")
        (tmp / "AndroidManifest.xml").write_text(MANIFEST_XML, encoding="utf-8")

        # Write native Java sources
        (src / "AppPrefs.java").write_text(APP_PREFS_JAVA, encoding="utf-8")
        (src / "LanScanner.java").write_text(LAN_SCANNER_JAVA, encoding="utf-8")
        (src / "AlertService.java").write_text(ALERT_SERVICE_JAVA, encoding="utf-8")
        (src / "MainActivity.java").write_text(MAIN_ACTIVITY_JAVA, encoding="utf-8")

        # Compile resources via aapt2
        flat_zip = tmp / "res.zip"
        run([AAPT2, "compile", "--dir", str(res), "-o", str(flat_zip)])
        base_apk = tmp / "base.apk"
        run([
            AAPT2, "link", "-o", str(base_apk),
            "-I", str(ANDROID_JAR),
            "--manifest", str(tmp / "AndroidManifest.xml"),
            "-A", str(assets),
            "--java", str(gen),
            str(flat_zip),
        ])

        # Compile Java -> .class -> classes.dex
        java_files = [str(p) for p in list(src.glob("*.java")) + list(gen.rglob("*.java"))]
        run([JAVAC, "-source", "11", "-target", "11", "-classpath", str(ANDROID_JAR), "-d", str(cls)] + java_files)
        class_files = [str(p) for p in cls.rglob("*.class")]
        run([JAVA, "-cp", D8_JAR, "com.android.tools.r8.D8", "--min-api", "24", "--lib", str(ANDROID_JAR), "--output", str(dex)] + class_files)

        # Package classes.dex into APK, zipalign, and sign (v2 + v3)
        with zipfile.ZipFile(base_apk, "a", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(dex / "classes.dex", "classes.dex")
        aligned = tmp / "aligned.apk"
        run([ZIPALIGN, "-f", "4", str(base_apk), str(aligned)])

        if not KEYSTORE.is_file():
            run([
                KEYTOOL, "-genkeypair", "-v", "-keystore", str(KEYSTORE),
                "-alias", "cctv", "-keyalg", "RSA", "-keysize", "2048",
                "-validity", "10000", "-storepass", "cctvsatpam", "-keypass", "cctvsatpam",
                "-dname", "CN=CCTV Satpam,O=Home,C=ID",
            ])

        run([
            JAVA, "-jar", APKSIGNER_JAR, "sign",
            "--ks", str(KEYSTORE), "--ks-pass", "pass:cctvsatpam",
            "--out", str(OUT_APK), str(aligned),
        ])
        verify = run([JAVA, "-jar", APKSIGNER_JAR, "verify", "--verbose", str(OUT_APK)])
        shutil.copy2(OUT_APK, V10_DIR / "CCTV-Satpam-v10.apk")
        print(f"APK STANDALONE v12 (ZERO VERCEL) BUILT: {OUT_APK} ({OUT_APK.stat().st_size:,} bytes)")
        print(verify.strip())


if __name__ == "__main__":
    build()
