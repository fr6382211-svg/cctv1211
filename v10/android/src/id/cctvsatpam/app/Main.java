package id.cctvsatpam.app;

import android.Manifest;
import android.app.Activity;
import android.app.KeyguardManager;
import android.app.NotificationManager;
import android.app.PictureInPictureParams;
import android.content.ActivityNotFoundException;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.media.MediaRecorder;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.MediaStore;
import android.provider.Settings;
import android.speech.RecognizerIntent;
import android.util.Log;
import android.util.Rational;
import android.view.View;
import android.view.WindowManager;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

/** Layar utama. Tampilannya ada di dalam aplikasi dan berbicara lewat Gerbang, jadi tetap terbuka walau laptop mati. */
public class Main extends Activity implements Gerbang.Hp {
    private static final int KUNCI = 5, BERKAS = 6, IZIN_MIK = 7, IZIN_LAIN = 8, DENGAR = 9;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private FrameLayout root;
    private WebView web;
    private View full;
    private WebChromeClient.CustomViewCallback fullDone;
    private ValueCallback<Uri[]> chooser;
    private MediaRecorder mic;
    private File voice;
    private boolean unlocked, asking, watching;
    private long away;
    private String origin = "";
    private JSONObject waiting = new JSONObject();      // permintaan dari luar aplikasi yang belum diambil halaman
    private volatile CompletableFuture<String> speech;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        root = new FrameLayout(this);
        root.setBackgroundColor(Ui.BG);
        setContentView(root);
        Jaga.channels(this);
        Net.watch(this);
        Net.moved = () -> ui.postDelayed(this::poke, 1200);
        Gerbang.hp = this;
        try { origin = Gerbang.open(this); } catch (IOException e) { Toast.makeText(this, "Aplikasi gagal dibuka. Mulai ulang HP lalu coba lagi.", Toast.LENGTH_LONG).show(); finish(); return; }
        Gerbang.allow();
        makeWeb();
        take(getIntent());
        web.loadUrl(origin + "/");
    }

    @Override
    protected void onDestroy() {
        ui.removeCallbacksAndMessages(null);
        stopMic();
        if (Gerbang.hp == this) { Gerbang.hp = null; Net.moved = null; }
        if (web != null) web.destroy();
        super.onDestroy();
    }

    /** Beri tahu halaman bahwa ada yang berubah: jaringan, izin, atau titipan. */
    private void poke() { if (web != null && !isFinishing()) web.evaluateJavascript("dispatchEvent(new Event('hp'))", null); }

    // ---------------------------------------------------------------- kunci
    @Override
    protected void onStart() {
        super.onStart();
        if (!asking && (away == 0 || System.currentTimeMillis() - away > 60_000)) {
            unlocked = false;
            Net.told(this, "aplikasi", "dibuka", "versi " + Net.VERSION);
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        if (!asking) away = System.currentTimeMillis();
        stopMic();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web == null) return;
        if (locked()) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);      // isi CCTV tidak tampak di daftar aplikasi
            web.setVisibility(View.INVISIBLE);
            if (!asking) ask();
            return;
        }
        if (!Net.prefs(this).getBoolean("kunci", false)) getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);
        web.setVisibility(View.VISIBLE);
        web.onResume();
        poke();
    }

    @Override
    protected void onPause() {
        if (web != null && !(Build.VERSION.SDK_INT >= 24 && isInPictureInPictureMode())) web.onPause();
        super.onPause();
    }

    private boolean locked() { return Net.prefs(this).getBoolean("kunci", false) && !unlocked; }

    @SuppressWarnings("deprecation")      // satu-satunya cara tanpa pustaka tambahan yang sama di semua versi Android
    private void ask() {
        Intent i = getSystemService(KeyguardManager.class).createConfirmDeviceCredentialIntent("CCTV Satpam", "Buka kunci untuk melihat CCTV");
        if (i == null) { unlocked = true; return; }      // PIN HP sudah dihapus pemiliknya
        asking = true;
        startActivityForResult(i, KUNCI);
    }

    @Override
    protected void onActivityResult(int what, int result, Intent d) {
        if (what == KUNCI) {
            asking = false;
            unlocked = result == RESULT_OK;
            away = System.currentTimeMillis();
            Net.told(this, "kunci", "buka kunci", unlocked ? "berhasil" : "dibatalkan atau gagal");
            if (unlocked) poke(); else finish();
        } else if (what == BERKAS && chooser != null) {
            chooser.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, d));
            chooser = null;
        } else if (what == DENGAR && speech != null) {
            List<String> got = result == RESULT_OK && d != null ? d.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS) : null;
            speech.complete(got == null || got.isEmpty() ? "" : got.get(0));
        }
    }

    // ---------------------------------------------------------------- permintaan dari luar
    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        setIntent(i);
        take(i);
        poke();
    }

    private void take(Intent i) {
        String a = String.valueOf(i.getAction());
        JSONObject d = new JSONObject();
        try {
            if (a.equals(Intent.ACTION_VIEW) && i.getData() != null) {
                String u = i.getData().getQueryParameter("u"), k = i.getData().getQueryParameter("k");
                if (u != null) d.put("sambung", u + (k != null && k.matches("[\\w-]{8,80}") ? "/#kode=" + k : ""));
            } else if (a.equals(Intent.ACTION_SEND) && i.getStringExtra(Intent.EXTRA_TEXT) != null) d.put("sambung", i.getStringExtra(Intent.EXTRA_TEXT));
            else if (a.equals("sirine") || a.equals("atur") || a.equals("pantau")) d.put("buka", a);
            else if (a.equals("lihat") && i.getStringExtra("eid") != null) { d.put("lihat", i.getStringExtra("eid")); Jaga.hush(this); }
        } catch (JSONException ignored) { }
        i.setAction(Intent.ACTION_MAIN);      // diputar ulang Android saat layar dibuat lagi: jangan diulang
        synchronized (this) { if (d.length() > 0) waiting = d; }
    }

    // ---------------------------------------------------------------- halaman
    private void makeWeb() {
        web = new WebView(this);
        web.setBackgroundColor(Ui.BG);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setTextZoom(100);
        s.setUserAgentString(s.getUserAgentString() + " " + Net.badge());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                if (r.getUrl().toString().startsWith(origin + "/")) return false;
                if (r.hasGesture()) outside(r.getUrl());
                return true;      // halaman lain tidak pernah dibuka di dalam aplikasi ini
            }

            @Override
            public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) {
                root.removeView(web);      // mesin tampilan dihentikan Android karena memori penuh
                web.destroy();
                makeWeb();
                web.loadUrl(origin + "/");
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onShowCustomView(View v, CustomViewCallback done) {
                full = v;
                fullDone = done;
                v.setBackgroundColor(0xFF000000);
                root.addView(v, new FrameLayout.LayoutParams(-1, -1));
                root.setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
                getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
            }

            @Override
            public void onHideCustomView() {
                if (full == null) return;
                root.removeView(full);
                full = null;
                root.setSystemUiVisibility(0);
                if (!watching) getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
                fullDone.onCustomViewHidden();
            }

            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> done, FileChooserParams p) {
                if (chooser != null) chooser.onReceiveValue(null);
                chooser = done;
                try { startActivityForResult(p.createIntent(), BERKAS); } catch (ActivityNotFoundException e) { chooser = null; return false; }
                return true;
            }

            @Override
            public void onPermissionRequest(PermissionRequest r) { r.deny(); }      // mikrofon dipakai lewat Gerbang, bukan lewat halaman
        });
        root.addView(web, 0, new FrameLayout.LayoutParams(-1, -1));
    }

    private void outside(Uri u) {
        String sc = String.valueOf(u.getScheme());
        if (!sc.equals("https") && !sc.equals("http") && !sc.equals("tel") && !sc.equals("mailto")) return;
        try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (ActivityNotFoundException e) { toast("Tidak ada aplikasi untuk membukanya"); }
    }

    @Override
    public void onBackPressed() {
        if (full != null) { web.getWebChromeClient().onHideCustomView(); return; }
        web.evaluateJavascript("window.satpamBack?window.satpamBack():0", r -> { if (!"1".equals(r)) moveTaskToBack(true); });
    }

    // ---------------------------------------------------------------- layar mengambang
    private boolean floating() {
        if (!getPackageManager().hasSystemFeature(PackageManager.FEATURE_PICTURE_IN_PICTURE)) return false;
        try { return enterPictureInPictureMode(new PictureInPictureParams.Builder().setAspectRatio(new Rational(16, 9)).build()); } catch (RuntimeException e) { return false; }
    }

    @Override
    protected void onUserLeaveHint() {
        super.onUserLeaveHint();
        if (watching && !asking && !locked() && Net.prefs(this).getBoolean("mengambang", false)) floating();
    }

    @Override
    public void onPictureInPictureModeChanged(boolean on, Configuration c) {
        super.onPictureInPictureModeChanged(on, c);
        web.evaluateJavascript("document.documentElement.classList.toggle('pip'," + on + ")", null);
    }

    private void toast(String s) { ui.post(() -> Toast.makeText(this, s, Toast.LENGTH_LONG).show()); }

    // ---------------------------------------------------------------- permintaan halaman
    /** Dijalankan di luar layar utama. Jawaban dengan "detail" berarti gagal. */
    @Override
    public JSONObject ask(String what, JSONObject d, byte[] raw) throws Exception {
        JSONObject r = new JSONObject();
        switch (what) {
            case "info": return info();
            case "titipan": synchronized (this) { JSONObject w = waiting; waiting = new JSONObject(); return w; }
            case "cari": return found(Net.scan(this), "");
            case "sambung": return join(d.optString("teks"));
            case "pakai": return use(Net.clean(d.optString("url")), d.optJSONArray("lain"));
            case "atur": return set(d.optString("kunci"), d.opt("nilai"));
            case "izin": ui.post(() -> allow(d.optString("apa"))); return r;
            case "senyap": Jaga.hush(this); return r;
            case "tonton": ui.post(() -> { watching = d.optBoolean("on"); if (watching) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); else if (full == null) getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); }); return r;
            case "mengambang": {
                CompletableFuture<Boolean> ok = new CompletableFuture<>();
                ui.post(() -> ok.complete(floating()));
                return ok.get(5, TimeUnit.SECONDS) ? r : r.put("detail", "HP ini tidak mendukung layar mengambang");
            }
            case "warna": ui.post(() -> {
                int top = d.optInt("atas", Ui.BG) | 0xFF000000, low = d.optInt("bawah", Ui.BG) | 0xFF000000;
                getWindow().setStatusBarColor(top);
                getWindow().setNavigationBarColor(low);
                web.setSystemUiVisibility((d.optBoolean("terang") ? View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR : 0) | (d.optBoolean("terang_atas") ? View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR : 0));
            }); return r;
            case "buka": ui.post(() -> outside(Uri.parse(d.optString("url")))); return r;
            case "langsung": ui.post(() -> startActivity(new Intent(this, Langsung.class))); return r;
            case "simpan": case "bagikan": return file(what, d.optString("path"), d.optString("name"), d.optString("type"), null);
            case "berkas": return file(d.optString("do", "simpan"), "", d.optString("name"), d.optString("type"), raw);
            case "bicara": return talk(d.optBoolean("on"));
            case "dengar": return listen();
            case "salin": Simpanan.sync(this, true); return Simpanan.info(this);
            case "bekal": return kit(d);
            case "perbarui": return fresh(d.optBoolean("pasang"));
            case "keluar": Gerbang.out(this); Net.base = ""; Net.retry(); return r;
            default: return r.put("detail", "Aplikasi ini belum mengenal perintah itu. Perbarui aplikasinya.");
        }
    }

    private JSONObject info() throws JSONException {
        SharedPreferences p = Net.prefs(this);
        NotificationManager nm = getSystemService(NotificationManager.class);
        JSONObject need = new JSONObject().put("notif", nm.areNotificationsEnabled()).put("baterai", getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName())).put("layar", Build.VERSION.SDK_INT < 34 || nm.canUseFullScreenIntent());
        JSONObject set = new JSONObject().put("kunci", p.getBoolean("kunci", false)).put("alarm", p.getBoolean("alarm", true)).put("hanya_bahaya", p.getBoolean("hanya_bahaya", false)).put("mengambang", p.getBoolean("mengambang", false)).put("simpanan", p.getBoolean("simpanan", true))
                .put("tenang", p.getBoolean("tenang", false)).put("tenang_dari", p.getString("tenang_dari", "22:00")).put("tenang_sampai", p.getString("tenang_sampai", "06:00")).put("tanpa", p.getString("tanpa", "")).put("diam", p.getLong("diam", 0) / 1000);
        return new JSONObject().put("versi", Net.VERSION).put("kode", BuildInfo.CODE).put("hp", Net.phone()).put("masuk", !Net.token(this).isEmpty()).put("kenal", !Net.known(this).isEmpty()).put("alamat", Net.base).put("atur", set).put("izin", need)
                .put("simpanan", Simpanan.info(this)).put("kamera", Darurat.has(this)).put("telegram", !Darurat.load(this).optString("telegram_token").isEmpty());
    }

    // ---------------------------------------------------------------- menyambung
    private JSONObject found(List<String> got, String code) throws JSONException {
        for (String s : got) if (!Net.token(this).isEmpty() && Net.check(this, s, 3000) == 2) { use(s, null); return new JSONObject().put("langsung", true).put("alamat", new JSONArray(got)).put("kode", code); }
        return new JSONObject().put("langsung", false).put("alamat", new JSONArray(got)).put("kode", code);
    }

    /** Teks dari bot Telegram atau ketikan. Alamat yang belum mengenal HP ini dikembalikan untuk ditanyakan dulu, supaya password tidak diketik di laptop tiruan. */
    private JSONObject join(String text) throws JSONException {
        List<String> ok = new ArrayList<>(), urls = Net.links(text);
        if (urls.isEmpty()) return new JSONObject().put("detail", "Alamatnya belum benar. Contoh: 192.168.1.11");
        for (String u : urls) if (Net.check(this, u, u.startsWith("http:") ? 2500 : 10000) > 0) ok.add(u);
        return ok.isEmpty() ? new JSONObject().put("detail", "Alamat itu tidak menjawab. Pastikan laptop CCTV menyala, lalu minta tautan baru dengan /link di bot Telegram.") : found(ok, Net.code(text));
    }

    private JSONObject use(String u, JSONArray others) throws JSONException {
        if (u.isEmpty()) return new JSONObject().put("detail", "Alamatnya belum benar");
        int r = Net.check(this, u, 9000);
        if (r == 0) return new JSONObject().put("detail", "Laptop itu tidak menjawab lagi");
        if (r == 1 && !Net.token(this).isEmpty()) Gerbang.out(this);      // kunci masuk lama tidak dikirim ke laptop yang tidak mengenalnya
        List<String> all = new ArrayList<>(Collections.singletonList(u));
        for (int i = 0; others != null && i < others.length() && others.length() <= 3; i++) if (!all.contains(others.optString(i))) all.add(others.optString(i));
        Net.remember(this, all);
        Net.base = u;
        Net.told(this, "aplikasi", "hubungkan ke laptop CCTV", u.startsWith("https") ? "lewat link luar rumah" : "lewat Wi-Fi rumah");
        return new JSONObject().put("alamat", u);
    }

    /** Alamat terbaru laptop, termasuk link luar rumah yang sering berganti, dan tampilan yang lebih baru. */
    static void learn(Context c) {
        JSONObject d = Net.call(c, "/api/app/info", "GET", null, 10000).json();
        JSONArray urls = d.optJSONArray("urls");
        List<String> all = new ArrayList<>();
        for (int i = 0; urls != null && i < urls.length(); i++) all.add(urls.optString(i));
        if (!all.isEmpty()) Net.remember(c, all);
        Tampilan.update(c);
    }

    private JSONObject kit(JSONObject d) throws JSONException {
        String why = "";
        switch (d.optString("aksi")) {
            case "ambil": why = Darurat.fetch(this); break;
            case "isi": why = Darurat.setup(this, d.optString("host").trim(), d.optString("user").trim(), d.optString("password").trim()); break;
            case "hapus": Darurat.clear(this); break;
            default: why = "Perintah tidak dikenal";
        }
        Net.told(this, "aplikasi", "kamera tanpa laptop: " + d.optString("aksi"), why.isEmpty() ? "berhasil" : "gagal: " + why);
        return why.isEmpty() ? new JSONObject().put("message", d.optString("aksi").equals("hapus") ? "Data kamera dihapus dari HP ini" : "Siap. Kamera bisa dibuka tanpa laptop di Wi-Fi rumah.") : new JSONObject().put("detail", why);
    }

    // ---------------------------------------------------------------- pengaturan HP ini
    private JSONObject set(String k, Object v) throws JSONException {
        SharedPreferences p = Net.prefs(this);
        boolean on = Boolean.TRUE.equals(v);
        String name;
        switch (k) {
            case "kunci":
                if (on && !getSystemService(KeyguardManager.class).isDeviceSecure()) return new JSONObject().put("detail", "Pasang dulu PIN atau sidik jari di pengaturan HP");
                unlocked = true;
                name = "kunci sidik jari";
                break;
            case "alarm": name = "alarm bahaya di HP"; break;
            case "hanya_bahaya": name = "hanya kejadian bahaya"; break;
            case "mengambang": name = "layar mengambang otomatis"; break;
            case "simpanan": name = "salinan data di HP"; break;
            case "tenang": name = "jam tenang"; break;
            case "tenang_dari": case "tenang_sampai":
                if (!String.valueOf(v).matches("([01]\\d|2[0-3]):[0-5]\\d")) return new JSONObject().put("detail", "Jamnya belum benar");
                p.edit().putString(k, String.valueOf(v)).commit();
                Net.told(this, "aplikasi", k.equals("tenang_dari") ? "jam tenang mulai" : "jam tenang selesai", String.valueOf(v));
                return new JSONObject();
            case "tanpa":
                p.edit().putString(k, String.valueOf(v).replaceAll("[^a-z,]", "")).commit();
                Net.told(this, "aplikasi", "pemberitahuan HP yang dimatikan", String.valueOf(v).isEmpty() ? "tidak ada" : String.valueOf(v));
                return new JSONObject();
            default: return new JSONObject().put("detail", "Pengaturan tidak dikenal");
        }
        p.edit().putBoolean(k, on).commit();
        Net.told(this, "aplikasi", name, on ? "dinyalakan" : "dimatikan");
        if (k.equals("alarm")) { if (on) Jaga.start(this); else Jaga.stop(this); }
        if (k.equals("simpanan") && !on) Simpanan.clear(this);
        if (k.equals("simpanan") && on) Net.BACK.execute(() -> Simpanan.sync(this, true));
        return new JSONObject();
    }

    private void allow(String what) {
        try {
            if (what.equals("notif")) {
                if (Build.VERSION.SDK_INT >= 33 && !Net.prefs(this).getBoolean("ditanya", false)) {
                    Net.prefs(this).edit().putBoolean("ditanya", true).apply();
                    requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, IZIN_LAIN);
                } else startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
            } else if (what.equals("baterai")) startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName())));
            else if (what.equals("layar") && Build.VERSION.SDK_INT >= 34) startActivity(new Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:" + getPackageName())));
        } catch (RuntimeException e) { toast("Buka lewat pengaturan HP"); }
    }

    @Override
    public void onRequestPermissionsResult(int what, String[] perms, int[] got) {
        boolean yes = got.length > 0 && got[0] == PackageManager.PERMISSION_GRANTED;
        if (got.length > 0) Net.told(this, "aplikasi", what == IZIN_MIK ? "izin mikrofon" : "izin " + perms[0].substring(perms[0].lastIndexOf('.') + 1).toLowerCase(Locale.ROOT).replace("post_notifications", "pemberitahuan").replace("write_external_storage", "penyimpanan"), yes ? "diizinkan" : "ditolak");
        if (what == IZIN_MIK) toast(yes ? "Mikrofon siap. Tahan tombolnya untuk bicara." : "Tanpa izin mikrofon, suara tidak bisa dikirim");
        poke();
    }

    private JSONObject fresh(boolean go) throws JSONException {
        JSONObject apk;
        Net.Answer a = Net.call(this, "/api/app/info", "GET", null, 10000);
        if (!a.ok()) return new JSONObject().put("detail", a.text());
        apk = a.json().optJSONObject("apk");
        boolean is = apk != null && apk.optInt("code") > BuildInfo.CODE;
        if (is && go) ui.post(() -> Pasang.start(this));
        if (go || !is) Net.told(this, "aplikasi", "periksa pembaruan aplikasi", is ? "memasang versi " + apk.optString("name") : "sudah terbaru");
        return new JSONObject().put("baru", is ? apk.optString("name") : "");
    }

    // ---------------------------------------------------------------- simpan dan bagikan
    private static String typeOf(String name, String given) {
        String n = name.toLowerCase(Locale.ROOT);
        return !given.isEmpty() ? given : n.endsWith(".jpg") ? "image/jpeg" : n.endsWith(".mp4") ? "video/mp4" : n.endsWith(".pdf") ? "application/pdf" : n.endsWith(".zip") ? "application/zip" : "application/octet-stream";
    }

    private JSONObject file(String act, String path, String name, String type, byte[] raw) throws IOException, JSONException {
        String n = name.replaceAll("[^\\w. -]", "_");
        if (n.isEmpty()) n = "cctv";
        if (raw == null && !path.startsWith("/api/")) return new JSONObject().put("detail", "File tidak dikenal");
        HttpURLConnection h = null;
        try {
            InputStream in;
            File kept = raw == null ? Simpanan.file(this, path.split("\\?")[0]) : null;
            if (raw != null) in = new ByteArrayInputStream(raw);
            else if (kept.isFile()) in = Files.newInputStream(kept.toPath());
            else {
                String b = Net.ready(this);
                if (b.isEmpty()) return new JSONObject().put("detail", "Laptop CCTV tidak terjangkau, dan file ini belum tersalin di HP");
                h = Net.open(this, b + path, "GET", 120000);
                if (h.getResponseCode() != 200) return new JSONObject().put("detail", "File itu sudah tidak ada");
                in = h.getInputStream();
            }
            try (InputStream x = in) {
                if (act.equals("bagikan")) share(x, n, typeOf(n, type)); else keep(x, n, typeOf(n, type));
            }
        } finally {
            if (h != null) h.disconnect();
        }
        Net.told(this, act.equals("bagikan") ? "bagikan" : "simpan", n, act.equals("bagikan") ? "pilihan aplikasi dibuka" : "tersimpan di folder Download");
        return new JSONObject().put("message", act.equals("bagikan") ? "" : "Tersimpan di folder Download");
    }

    private void keep(InputStream in, String name, String type) throws IOException { keep(this, in, name, type); }

    static void keep(Context c, InputStream in, String name, String type) throws IOException {
        if (Build.VERSION.SDK_INT >= 29) {
            ContentValues v = new ContentValues();
            v.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
            v.put(MediaStore.MediaColumns.MIME_TYPE, type);
            v.put(MediaStore.MediaColumns.IS_PENDING, 1);
            Uri u = c.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
            if (u == null) throw new IOException("penyimpanan HP menolak");
            try (OutputStream o = c.getContentResolver().openOutputStream(u)) { Simpanan.pour(in, o); } catch (IOException e) { c.getContentResolver().delete(u, null, null); throw e; }
            v.clear();
            v.put(MediaStore.MediaColumns.IS_PENDING, 0);
            c.getContentResolver().update(u, v, null, null);
            return;
        }
        if (c.checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            if (c instanceof Activity) ((Activity) c).runOnUiThread(() -> ((Activity) c).requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, IZIN_LAIN));
            throw new IOException("izinkan penyimpanan dulu, lalu coba lagi");
        }
        File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        dir.mkdirs();
        try (OutputStream o = new FileOutputStream(new File(dir, name))) { Simpanan.pour(in, o); }
    }

    private void share(InputStream in, String name, String type) throws IOException {
        File dir = new File(getCacheDir(), "bagi");
        dir.mkdirs();
        File[] old = dir.listFiles();
        for (File f : old == null ? new File[0] : old) if (System.currentTimeMillis() - f.lastModified() > 3600_000) f.delete();
        File f = new File(dir, name);
        try (OutputStream o = new FileOutputStream(f)) { Simpanan.pour(in, o); }
        Uri u = new Uri.Builder().scheme("content").authority(getPackageName() + ".berkas").appendPath(name).build();
        Intent i = new Intent(Intent.ACTION_SEND).setType(type).putExtra(Intent.EXTRA_STREAM, u).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        i.setClipData(android.content.ClipData.newRawUri(name, u));
        ui.post(() -> startActivity(Intent.createChooser(i, "Bagikan")));
    }

    // ---------------------------------------------------------------- suara
    private JSONObject listen() throws Exception {
        CompletableFuture<String> f = speech = new CompletableFuture<>();
        ui.post(() -> {
            Intent i = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM).putExtra(RecognizerIntent.EXTRA_LANGUAGE, "id-ID").putExtra(RecognizerIntent.EXTRA_PROMPT, "Silakan bicara");
            try { startActivityForResult(i, DENGAR); } catch (ActivityNotFoundException e) { f.complete(null); }
        });
        String s = f.get(60, TimeUnit.SECONDS);
        return s == null ? new JSONObject().put("detail", "HP ini belum punya pengetikan suara. Pasang aplikasi Google.") : new JSONObject().put("teks", s);
    }

    private JSONObject talk(boolean on) throws JSONException {
        if (on) {
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                ui.post(() -> requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, IZIN_MIK));
                return new JSONObject().put("detail", "Izinkan mikrofon dulu");
            }
            return startMic() ? new JSONObject() : new JSONObject().put("detail", "Mikrofon sedang dipakai aplikasi lain");
        }
        if (!stopMic()) return new JSONObject().put("detail", "Tahan tombolnya sambil bicara");
        try {
            Net.Answer a = Net.call(this, "/api/talk", "POST", Files.readAllBytes(voice.toPath()), "audio/mp4", 60000);
            if (a.code == 0) Net.told(this, "aplikasi", "bicara lewat kamera", "gagal: laptop tidak terjangkau");
            return new JSONObject().put(a.ok() ? "message" : "detail", a.text());
        } catch (IOException e) {
            return new JSONObject().put("detail", "Suara gagal dikirim");
        } finally {
            voice.delete();
        }
    }

    @SuppressWarnings("deprecation")
    private synchronized boolean startMic() {
        stopMic();
        try {
            voice = new File(getCacheDir(), "bicara.m4a");
            mic = new MediaRecorder();
            mic.setAudioSource(MediaRecorder.AudioSource.VOICE_COMMUNICATION);
            mic.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
            mic.setAudioEncoder(MediaRecorder.AudioEncoder.AAC);
            mic.setAudioSamplingRate(16000);
            mic.setAudioEncodingBitRate(48000);
            mic.setMaxDuration(60_000);
            mic.setOutputFile(voice.getPath());
            mic.prepare();
            mic.start();
            return true;
        } catch (IOException | RuntimeException e) {
            Log.w("cctv", "mikrofon", e);
            stopMic();
            return false;
        }
    }

    private synchronized boolean stopMic() {
        if (mic == null) return false;
        boolean ok = true;
        try { mic.stop(); } catch (RuntimeException e) { ok = false; }      // dilepas terlalu cepat: belum ada suara
        mic.release();
        mic = null;
        return ok;
    }
}
