package id.cctvsatpam.app;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.app.KeyguardManager;
import android.content.ActivityNotFoundException;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.media.MediaRecorder;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.util.Base64;
import android.view.View;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** Layar utama: tampilan CCTV dari laptop, ditambah kemampuan yang tidak dimiliki browser. */
public class Main extends Activity {
    private static final int KUNCI = 5, BERKAS = 6, IZIN_MIK = 7, IZIN_LAIN = 8;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private FrameLayout root, cover;
    private WebView web;
    private View full;
    private WebChromeClient.CustomViewCallback fullDone;
    private ValueCallback<Uri[]> chooser;
    private MediaRecorder mic;
    private File voice;
    private volatile boolean trusted;            // halaman yang tampil benar berasal dari laptop CCTV
    private boolean unlocked, asking, offered, searching;
    private long away;
    private volatile String page = "";          // alamat halaman yang sedang tampil; Net.base bisa lebih dulu berpindah
    private String code = "", eid = "";
    private ConnectivityManager.NetworkCallback net;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        root = new FrameLayout(this);
        root.setBackgroundColor(Ui.BG);
        cover = new FrameLayout(this);
        cover.setBackgroundColor(Ui.BG);
        setContentView(root);
        Jaga.channels(this);
        makeWeb();
        net = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(Network n) { ui.removeCallbacks(moved); ui.postDelayed(moved, 1500); }
        };
        getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(net);
        wait("Mencari laptop CCTV...");
        take(getIntent());
    }

    @Override
    protected void onDestroy() {
        getSystemService(ConnectivityManager.class).unregisterNetworkCallback(net);
        ui.removeCallbacksAndMessages(null);
        stopMic();
        web.destroy();
        super.onDestroy();
    }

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
        if (locked()) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);      // isi CCTV tidak tampak di daftar aplikasi
            web.setVisibility(View.INVISIBLE);
            if (!asking) ask();
            return;
        }
        getWindow().clearFlags(Net.prefs(this).getBoolean("kunci", false) ? 0 : WindowManager.LayoutParams.FLAG_SECURE);
        web.setVisibility(View.VISIBLE);
        web.onResume();
        if (trusted && System.currentTimeMillis() - away > 60_000) { ui.removeCallbacks(moved); ui.post(moved); }
    }

    @Override
    protected void onPause() {
        web.onPause();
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
            if (unlocked) go(); else finish();
        } else if (what == BERKAS && chooser != null) {
            chooser.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, d));
            chooser = null;
        }
    }

    // ---------------------------------------------------------------- permintaan dari luar
    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        setIntent(i);
        take(i);
    }

    private String action = "";
    private List<String> offeredUrls = new ArrayList<>();

    private void take(Intent i) {
        String a = String.valueOf(i.getAction());
        action = "";
        if (a.equals(Intent.ACTION_VIEW) && i.getData() != null) {
            String u = i.getData().getQueryParameter("u"), k = i.getData().getQueryParameter("k");
            if (u != null) offeredUrls = Net.links(u);
            code = k != null && k.matches("[\\w-]{8,80}") ? k : "";
        } else if (a.equals(Intent.ACTION_SEND) && i.getStringExtra(Intent.EXTRA_TEXT) != null) {
            String s = i.getStringExtra(Intent.EXTRA_TEXT);
            offeredUrls = Net.links(s);
            code = Net.code(s);
            if (offeredUrls.isEmpty()) Toast.makeText(this, "Tidak ada alamat CCTV di teks itu", Toast.LENGTH_LONG).show();
        } else if (a.equals("sirine") || a.equals("atur") || a.equals("cari") || a.equals("lihat")) {
            action = a;
            eid = a.equals("lihat") && i.getStringExtra("eid") != null ? i.getStringExtra("eid") : "";
        }
        i.setAction(Intent.ACTION_MAIN);      // diputar ulang Android saat layar dibuat lagi: jangan diulang
        if (!locked()) go();
    }

    /** Lanjutkan yang diminta, sesudah kunci terbuka. */
    private void go() {
        if (!offeredUrls.isEmpty()) { join(offeredUrls); offeredUrls = new ArrayList<>(); return; }
        switch (action) {
            case "atur": startActivity(new Intent(this, Atur.class)); break;
            case "sirine": siren(); break;
            case "cari": action = ""; trusted = false; connect(true); return;
            case "lihat": Jaga.hush(this); if (trusted && !eid.isEmpty()) open(page); break;
            default: break;
        }
        action = "";
        if (!trusted) connect(false);
    }

    private void siren() {
        new AlertDialog.Builder(this).setMessage("Bunyikan sirine sekarang?").setNegativeButton("Batal", (d, w) -> Net.told(this, "sirine", "bunyikan", "dibatalkan")).setPositiveButton("Bunyikan", (d, w) -> Net.BACK.execute(() -> {
            try {
                Net.Answer a = Net.call(this, "/api/siren", "POST", new JSONObject().put("on", true), 15000);
                if (a.code == 0) Net.told(this, "sirine", "bunyikan", "gagal: laptop tidak terjangkau");
                toast(a.ok() ? "Sirine menyala" : a.text());
            } catch (JSONException ignored) { }
        })).show();
    }

    // ---------------------------------------------------------------- menyambung
    private final Runnable moved = this::recheck;

    /** Pindah Wi-Fi atau data seluler: alamatnya diperiksa lagi, layarnya hanya dimuat ulang bila alamatnya berubah. */
    private void recheck() {
        if (searching || locked()) return;
        String old = page;
        if (!trusted) { connect(false); return; }
        Net.BACK.execute(() -> {
            String now = Net.find(this);
            ui.post(() -> { if (!now.isEmpty() && !now.equals(old) && !isFinishing()) open(now); });
        });
    }

    private void connect(boolean wide) {
        if (searching) return;
        searching = true;
        wait("Mencari laptop CCTV...");
        Net.BACK.execute(() -> {
            String u = wide ? "" : Net.find(this);
            if (!u.isEmpty()) { ui.post(() -> { searching = false; open(u); }); return; }
            List<String> got = Net.scan(this);
            if (wide) { String k = Net.find(this); if (!k.isEmpty() && !got.contains(k)) got.add(k); }
            String sure = "";
            for (String s : got) if (!Net.token(this).isEmpty() && Net.check(this, s, 3000) == 2) sure = s;
            String done = sure;
            ui.post(() -> {
                searching = false;
                if (isFinishing()) return;
                if (!done.isEmpty()) { Net.base = done; Net.remember(this, Collections.singletonList(done)); open(done); }
                else if (got.isEmpty()) panel("Laptop CCTV belum ketemu", Net.known(this).isEmpty()
                        ? "Sambungkan HP ke Wi-Fi rumah lalu tekan Cari lagi. Dari luar rumah, ketik /link di bot Telegram, lalu bagikan pesannya ke aplikasi ini."
                        : "Mungkin laptopnya mati, atau link luar rumah sudah berganti. Ketik /link di bot Telegram, lalu bagikan pesannya ke aplikasi ini.");
                else confirm(got);
            });
        });
    }

    /** Alamat dari tautan: dicoba satu per satu, yang sudah mengenal HP ini langsung dibuka. */
    private void join(List<String> urls) {
        wait("Menyambungkan...");
        searching = true;
        Net.BACK.execute(() -> {
            List<String> ok = new ArrayList<>();
            for (String u : urls) {
                int r = Net.check(this, u, u.startsWith("http:") ? 2500 : 10000);
                if (r == 2) { ok.clear(); ok.add(u); break; }
                if (r == 1) ok.add(u);
            }
            boolean sure = ok.size() == 1 && Net.check(this, ok.get(0), 8000) == 2;
            ui.post(() -> {
                searching = false;
                if (isFinishing()) return;
                if (ok.isEmpty()) panel("Alamat itu tidak menjawab", "Pastikan laptop CCTV menyala, lalu minta tautan baru dengan /link di bot Telegram. Tautan lama bisa sudah berganti.");
                else if (sure) use(ok.get(0), urls); else confirm(ok);
            });
        });
    }

    /** Alamat yang belum pernah mengenal HP ini selalu ditanyakan dulu, supaya password tidak diketik di halaman tiruan. */
    private void confirm(List<String> found) {
        String u = found.get(0);
        LinearLayout l = Ui.col(this, 24);
        Ui.add(l, Ui.text(this, "Laptop CCTV ditemukan", 26, Ui.INK, true), 0);
        Ui.add(l, Ui.text(this, u + "\n\nLanjutkan hanya bila alamat ini dari laptop atau bot Telegram milikmu sendiri.", 16, Ui.DIM, false), 8);
        for (String s : found) Ui.add(l, Ui.button(this, found.size() == 1 ? "Sambungkan" : "Sambungkan ke " + s.replaceFirst("https?://", ""), s.equals(u) ? 1 : 0, v -> use(s, found)), 18);
        Ui.add(l, Ui.button(this, "Batal", 0, v -> { code = ""; panel("Hubungkan ke laptop CCTV", "Di Wi-Fi rumah laptopnya dicari sendiri. Dari luar rumah, bagikan pesan /link dari bot Telegram ke aplikasi ini."); }), 10);
        show(l);
    }

    private void use(String u, List<String> others) {
        List<String> all = new ArrayList<>();
        all.add(u);
        for (String s : others) if (!s.equals(u) && others.size() <= 3) all.add(s);
        Net.remember(this, all);
        Net.base = u;
        Net.told(this, "aplikasi", "hubungkan ke laptop CCTV", u.startsWith("https") ? "lewat link luar rumah" : "lewat Wi-Fi rumah");
        open(u);
    }

    private void open(String u) {
        wait("Membuka CCTV...");
        if (code.isEmpty() && !Net.token(this).isEmpty()) Net.carry(this, u);
        String k = code;
        code = "";
        String e = eid;
        eid = "";
        page = u;
        web.stopLoading();
        web.loadUrl(u + "/" + (!k.isEmpty() ? "?masuk#kode=" + k : e.isEmpty() ? "" : "?lihat=" + Uri.encode(e)));
    }

    // ---------------------------------------------------------------- layar bantu
    private void wait(String s) {
        LinearLayout l = Ui.col(this, 24);
        Ui.add(l, Ui.text(this, "CCTV Satpam", 26, Ui.INK, true), 0);
        Ui.add(l, Ui.text(this, s, 16, Ui.DIM, false), 8);
        show(l);
    }

    private void panel(String title, String why) {
        LinearLayout l = Ui.col(this, 24);
        Ui.add(l, Ui.text(this, title, 26, Ui.INK, true), 0);
        Ui.add(l, Ui.text(this, why, 16, Ui.DIM, false), 8);
        Ui.add(l, Ui.button(this, "Cari lagi", 1, v -> connect(false)), 22);
        EditText e = Ui.input(this, "Alamat atau tautan dari bot Telegram");
        e.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        Ui.add(l, e, 26);
        Ui.add(l, Ui.button(this, "Sambungkan", 0, v -> {
            String s = e.getText().toString();
            List<String> urls = Net.links(s);
            if (urls.isEmpty()) { Toast.makeText(this, "Alamatnya belum benar. Contoh: 192.168.1.11", Toast.LENGTH_LONG).show(); return; }
            code = Net.code(s);
            join(urls);
        }), 10);
        Ui.add(l, Ui.button(this, "Pengaturan aplikasi", 0, v -> startActivity(new Intent(this, Atur.class))), 26);
        show(l);
    }

    private void show(LinearLayout l) {
        ScrollView s = new ScrollView(this);
        s.setFillViewport(true);
        l.setGravity(android.view.Gravity.CENTER_VERTICAL);
        s.addView(l);
        cover.removeAllViews();
        cover.addView(s);
        if (cover.getParent() == null) root.addView(cover);
    }

    private void toast(String s) { ui.post(() -> Toast.makeText(this, s, Toast.LENGTH_LONG).show()); }

    // ---------------------------------------------------------------- halaman web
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
        s.setUserAgentString(s.getUserAgentString() + " " + Net.badge());
        web.addJavascriptInterface(new Bridge(), "SatpamHP");
        web.setWebViewClient(new WebViewClient() {
            private boolean failed;

            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                if (!page.isEmpty() && Net.origin(r.getUrl().toString()).equals(page)) return false;
                String sc = String.valueOf(r.getUrl().getScheme());
                if (r.hasGesture() && (sc.equals("https") || sc.equals("http") || sc.equals("tel") || sc.equals("mailto"))) {
                    try { startActivity(new Intent(Intent.ACTION_VIEW, r.getUrl())); } catch (ActivityNotFoundException e) { toast("Tidak ada aplikasi untuk membukanya"); }
                }
                return true;      // halaman lain tidak pernah dibuka di dalam aplikasi ini
            }

            @Override
            public void onPageStarted(WebView v, String url, Bitmap icon) {
                failed = false;
                trusted = !page.isEmpty() && Net.origin(url).equals(page);
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (!r.isForMainFrame()) return;
                failed = true;
                trusted = false;
                panel("Laptop CCTV tidak terjangkau", "Periksa internet HP ini, lalu tekan Cari lagi.");
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (failed || !trusted) return;
                root.removeView(cover);
                web.requestFocus();
                ui.removeCallbacks(signed);
                ui.postDelayed(signed, 1500);
            }

            @Override
            public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) {
                root.removeView(web);      // mesin tampilan dihentikan Android karena memori penuh
                web.destroy();
                trusted = false;
                makeWeb();
                connect(false);
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onShowCustomView(View v, CustomViewCallback done) {
                full = v;
                fullDone = done;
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
                getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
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
            public void onPermissionRequest(PermissionRequest r) { r.deny(); }      // mikrofon dipakai lewat Bridge, bukan lewat halaman
        });
        web.setDownloadListener((url, agent, disposition, type, size) -> {
            if (!trusted || !Net.origin(url).equals(page) || !canWrite()) return;
            String name = URLUtil.guessFileName(url, disposition, type);
            DownloadManager.Request r = new DownloadManager.Request(Uri.parse(url)).setTitle(name).setMimeType(type).addRequestHeader("Cookie", "satpam=" + Net.token(this)).addRequestHeader("User-Agent", Net.agent())
                    .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED).setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
            getSystemService(DownloadManager.class).enqueue(r);
            toast("Mengunduh " + name + " ke folder Download");
        });
        root.addView(web, 0, new FrameLayout.LayoutParams(-1, -1));
    }

    /** Sesudah halaman terbuka: simpan kunci masuk, alamat terbaru, dan nyalakan penjaga alarm. Diulang sampai pengguna masuk. */
    private final Runnable signed = new Runnable() {
        @Override
        public void run() {
            if (!trusted || isFinishing()) return;
            String old = Net.token(Main.this), u = page;
            Net.keep(Main.this, u);
            if (Net.token(Main.this).isEmpty()) {
                if (!old.isEmpty()) Jaga.stop(Main.this);
                ui.postDelayed(this, 3000);
                return;
            }
            ui.postDelayed(this, 30_000);      // keluar atau berganti akun ikut terbaca
            if (old.equals(Net.token(Main.this)) && offered) return;
            offered = true;
            Net.tellWaiting(Main.this);
            Jaga.start(Main.this);
            if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, IZIN_LAIN);
            Net.BACK.execute(() -> {
                JSONObject d = Net.call(Main.this, "/api/app/info", "GET", null, 10000).json();
                JSONArray urls = d.optJSONArray("urls");
                List<String> all = new ArrayList<>();
                for (int i = 0; urls != null && i < urls.length(); i++) all.add(urls.optString(i));
                if (!all.isEmpty()) Net.remember(Main.this, all);
                JSONObject apk = d.optJSONObject("apk");
                if (apk != null && apk.optInt("code") > BuildInfo.CODE) ui.post(() -> { if (!isFinishing()) new AlertDialog.Builder(Main.this).setMessage("Aplikasi CCTV versi " + apk.optString("name") + " sudah ada. Pasang sekarang?").setPositiveButton("Pasang", (x, w) -> Pasang.start(Main.this)).setNegativeButton("Nanti", null).show(); });
            });
        }
    };

    @Override
    public void onBackPressed() {
        if (full != null) { web.getWebChromeClient().onHideCustomView(); return; }
        if (cover.getParent() != null || !trusted) { moveTaskToBack(true); return; }
        web.evaluateJavascript("(()=>{const d=[...document.querySelectorAll('dialog[open]')].pop();if(d){d.close();return 1}const n=document.querySelector('nav button');if(n&&!n.hasAttribute('aria-current')){n.click();return 1}return 0})()",
                r -> { if (!"1".equals(r)) moveTaskToBack(true); });
    }

    // ---------------------------------------------------------------- kemampuan HP untuk halaman web
    private boolean canWrite() {
        if (Build.VERSION.SDK_INT >= 29 || checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED) return true;
        ui.post(() -> requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, IZIN_LAIN));
        toast("Izinkan penyimpanan, lalu unduh lagi");
        return false;
    }

    private final class Bridge {
        @JavascriptInterface
        public void settings() { if (trusted) ui.post(() -> startActivity(new Intent(Main.this, Atur.class))); }

        @JavascriptInterface
        public void hush() { if (trusted) Jaga.hush(Main.this); }

        @JavascriptInterface
        public void save(String name, String type, String data) {
            if (!trusted || !canWrite()) return;
            String file = name.replaceAll("[^\\w. -]", "_"), got = "gagal disimpan";
            try {
                byte[] raw = Base64.decode(data, Base64.DEFAULT);
                if (Build.VERSION.SDK_INT >= 29) {
                    ContentValues v = new ContentValues();
                    v.put(MediaStore.MediaColumns.DISPLAY_NAME, file);
                    v.put(MediaStore.MediaColumns.MIME_TYPE, type == null || type.isEmpty() ? "application/octet-stream" : type);
                    Uri u = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                    if (u == null) throw new IOException("penyimpanan");
                    try (OutputStream o = getContentResolver().openOutputStream(u)) { o.write(raw); }
                } else {
                    File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
                    dir.mkdirs();
                    try (OutputStream o = new FileOutputStream(new File(dir, file))) { o.write(raw); }
                }
                got = "tersimpan di folder Download";
            } catch (IOException | RuntimeException e) {
                android.util.Log.w("cctv", "simpan", e);
            }
            toast(file + " " + got);
            Net.told(Main.this, "simpan", file, got);
        }

        /** Tahan untuk bicara. Mengembalikan false bila belum bisa merekam. */
        @JavascriptInterface
        public boolean talk(boolean on) {
            if (!trusted) return false;
            if (!on) { sendVoice(); return true; }
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                ui.post(() -> requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, IZIN_MIK));
                return false;
            }
            return startMic();
        }
    }

    @Override
    public void onRequestPermissionsResult(int what, String[] perms, int[] got) {
        boolean yes = got.length > 0 && got[0] == PackageManager.PERMISSION_GRANTED;
        if (got.length > 0) Net.told(this, "aplikasi", what == IZIN_MIK ? "izin mikrofon" : "izin " + perms[0].substring(perms[0].lastIndexOf('.') + 1).toLowerCase(java.util.Locale.ROOT).replace("post_notifications", "pemberitahuan").replace("write_external_storage", "penyimpanan"), yes ? "diizinkan" : "ditolak");
        if (what == IZIN_MIK) toast(yes ? "Mikrofon siap. Tahan tombolnya untuk bicara." : "Tanpa izin mikrofon, suara tidak bisa dikirim");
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
            stopMic();
            toast("Mikrofon sedang dipakai aplikasi lain");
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

    private void sendVoice() {
        if (!stopMic()) { toast("Tahan tombolnya sambil bicara"); return; }
        Net.BACK.execute(() -> {
            try {
                Net.Answer a = Net.call(this, "/api/talk", "POST", Files.readAllBytes(voice.toPath()), "audio/mp4", 60000);
                if (a.code == 0) Net.told(this, "aplikasi", "bicara lewat kamera", "gagal: laptop tidak terjangkau");
                toast(a.text());
            } catch (IOException e) {
                toast("Suara gagal dikirim");
            } finally {
                voice.delete();
            }
        });
    }
}
