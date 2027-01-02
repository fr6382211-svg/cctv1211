package id.cctvsatpam.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** Sambungan ke laptop CCTV: mencari alamat yang hidup, memastikan laptopnya benar, mengirim perintah, dan melaporkan aktivitas. */
final class Net {
    static final String VERSION = BuildInfo.NAME;
    static final ExecutorService BACK = Executors.newCachedThreadPool();
    private static final ExecutorService REPORT = Executors.newSingleThreadExecutor();
    private static final Pattern LINK = Pattern.compile("https?://[^\\s\"<>]+", Pattern.CASE_INSENSITIVE);
    static volatile String base = "";      // alamat yang sedang dipakai, sudah terbukti laptop yang benar

    private Net() { }

    static final class Answer {
        int code;
        byte[] raw = new byte[0];

        boolean ok() { return code >= 200 && code < 300; }

        JSONObject json() {
            try { return new JSONObject(new String(raw, StandardCharsets.UTF_8)); } catch (JSONException e) { return new JSONObject(); }
        }

        /** Kalimat yang bisa dibaca orang. */
        String text() {
            if (code == 0) return "Laptop CCTV tidak terjangkau";
            JSONObject d = json();
            String s = d.optString("message", "");
            if (s.isEmpty() && d.opt("detail") instanceof String) s = d.optString("detail");
            return s.isEmpty() ? ok() ? "Berhasil" : "Gagal (" + code + ")" : s;
        }
    }

    static SharedPreferences prefs(Context c) { return c.getApplicationContext().getSharedPreferences("cctv", Context.MODE_PRIVATE); }

    static String token(Context c) { return prefs(c).getString("tok", ""); }

    static String phone() { return (Build.MANUFACTURER + " " + Build.MODEL).replaceAll("[^\\x20-\\x7e]|[;()]", " ").trim(); }

    static String badge() { return "CCTVSatpamApp/" + VERSION + " (" + phone() + ")"; }

    static String agent() { return "Mozilla/5.0 (Linux; Android " + Build.VERSION.RELEASE + ") " + badge(); }

    // ---------------------------------------------------------------- alamat
    /** Asal alamat saja (skema, nama, port). Kosong bila tidak layak: http hanya boleh untuk alamat di dalam rumah. */
    static String clean(String raw) {
        try {
            String s = raw.trim();
            if (!s.contains("://")) s = (home(s.split("[:/]")[0]) ? "http://" : "https://") + s;
            URI u = new URI(s.split("[#?]")[0]);
            String scheme = String.valueOf(u.getScheme()).toLowerCase(), host = u.getHost();
            if (host == null || u.getUserInfo() != null) return "";
            host = host.toLowerCase();
            int port = u.getPort();
            if (scheme.equals("http") && home(host)) return "http://" + host + ":" + (port < 0 ? s.matches("(?i)http://[^/]*:80(/.*)?") ? 80 : 8000 : port);
            return scheme.equals("https") ? "https://" + host + (port < 0 || port == 443 ? "" : ":" + port) : "";
        } catch (Exception e) {
            return "";
        }
    }

    static boolean home(String host) {
        return host.matches("(10\\.\\d+|192\\.168|172\\.(1[6-9]|2\\d|3[01]))\\.\\d+\\.\\d+") || host.toLowerCase().endsWith(".local") || host.toLowerCase().endsWith(".lan");
    }

    static String origin(String url) { return url == null ? "" : clean(url); }

    static List<String> known(Context c) {
        List<String> out = new ArrayList<>();
        for (String s : prefs(c).getString("urls", "").split(" ")) if (!s.isEmpty()) out.add(s);
        return out;
    }

    /** Alamat rumah didahulukan karena paling cepat. Yang terbaru paling depan, paling banyak tiga tiap jenis. */
    static synchronized void remember(Context c, List<String> fresh) {
        Set<String> all = new LinkedHashSet<>();
        for (String s : fresh) if (!clean(s).isEmpty()) all.add(clean(s));
        all.addAll(known(c));
        StringBuilder in = new StringBuilder(), out = new StringBuilder();
        int a = 0, b = 0;
        for (String s : all) {
            if (s.startsWith("http:")) { if (a++ < 3) in.append(s).append(' '); } else if (b++ < 3) out.append(s).append(' ');
        }
        prefs(c).edit().putString("urls", (in.toString() + out).trim()).apply();
    }

    static List<String> links(String text) {
        List<String> out = new ArrayList<>();
        Matcher m = LINK.matcher(text);
        while (m.find()) if (!clean(m.group()).isEmpty()) out.add(clean(m.group()));
        if (out.isEmpty() && text.trim().matches("[\\w.-]+(:\\d+)?") && text.contains(".") && !clean(text).isEmpty()) out.add(clean(text));
        return out;
    }

    static String code(String text) {
        Matcher m = Pattern.compile("#kode=([\\w-]{8,80})").matcher(text);
        return m.find() ? m.group(1) : "";
    }

    /** 2 = laptop yang mengenal sesi HP ini, 1 = ada sistem CCTV di sana tetapi belum kenal, 0 = bukan. */
    static int check(Context c, String url, int timeout) {
        String tok = token(c), key = tok.isEmpty() ? "" : hex(sha(tok)), nonce = nonce();
        Answer a = http(url + "/api/app/hello?n=" + nonce + (key.isEmpty() ? "" : "&id=" + key.substring(0, 16)), "GET", "", null, "", timeout);
        JSONObject d = a.json();
        if (!a.ok() || !"cctv-satpam".equals(d.optString("app"))) return 0;
        if (key.isEmpty()) return 1;
        return MessageDigest.isEqual(hmac(key, nonce).getBytes(StandardCharsets.UTF_8), d.optString("proof").getBytes(StandardCharsets.UTF_8)) ? 2 : 1;
    }

    /** Cari alamat yang hidup dan terbukti, semuanya dicoba bersamaan. Alamat yang belum terbukti tidak pernah diberi kunci masuk. */
    static synchronized String find(Context c) {
        boolean signed = !token(c).isEmpty();
        List<java.util.concurrent.Future<Integer>> jobs = new ArrayList<>();
        List<String> all = known(c);
        for (String u : all) jobs.add(BACK.submit(() -> check(c, u, u.startsWith("http:") ? 1800 : 8000)));
        for (int i = 0; i < all.size(); i++) {      // urut: alamat rumah didahulukan
            try {
                int r = jobs.get(i).get(10, TimeUnit.SECONDS);
                if (r == 2 || (r == 1 && !signed)) return base = all.get(i);
            } catch (Exception ignored) { }
        }
        return base = "";
    }

    /** Cari laptop CCTV di Wi-Fi ini, tanpa perlu tahu alamat IP. */
    static List<String> scan(Context c) {
        List<String> found = Collections.synchronizedList(new ArrayList<>());
        ExecutorService pool = Executors.newFixedThreadPool(48);
        try {
            for (NetworkInterface n : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!n.isUp() || n.isLoopback()) continue;
                for (InterfaceAddress ia : n.getInterfaceAddresses()) {
                    InetAddress me = ia.getAddress();
                    if (!(me instanceof Inet4Address) || !me.isSiteLocalAddress() || n.getName().startsWith("rmnet") || n.getName().startsWith("ccmni")) continue;
                    String net = me.getHostAddress().substring(0, me.getHostAddress().lastIndexOf('.') + 1);
                    for (int i = 1; i < 255; i++) {
                        String ip = net + i;
                        pool.execute(() -> {
                            try (Socket s = new Socket()) { s.connect(new InetSocketAddress(ip, 8000), 700); } catch (IOException e) { return; }
                            if (check(c, "http://" + ip + ":8000", 3000) > 0) found.add("http://" + ip + ":8000");
                        });
                    }
                }
            }
        } catch (IOException ignored) {
        }
        pool.shutdown();
        try { pool.awaitTermination(15, TimeUnit.SECONDS); } catch (InterruptedException ignored) { }
        pool.shutdownNow();
        return new ArrayList<>(found);
    }

    // ---------------------------------------------------------------- sesi
    /** Kunci masuk hanya disimpan di sini. Halaman di dalam aplikasi tidak pernah memegangnya. */
    static void token(Context c, String tok) { prefs(c).edit().putString("tok", tok).commit(); }

    private static volatile long failed;      // terakhir kali semua alamat tidak menjawab

    /** Alamat yang siap dipakai, atau kosong bila laptop sedang tidak terjangkau. Yang baru saja gagal tidak dicoba lagi selama beberapa detik. */
    static String ready(Context c) {
        if (!base.isEmpty()) return base;
        synchronized (Net.class) {
            if (!base.isEmpty()) return base;
            if (System.currentTimeMillis() - failed < 7000) return "";
            String u = find(c);
            if (u.isEmpty()) failed = System.currentTimeMillis();
            return u;
        }
    }

    static void lost(String used) { if (base.equals(used)) base = ""; }

    static void retry() { failed = 0; }

    private static boolean watching;

    /** Pindah jaringan: alamat yang sama bisa milik perangkat lain, jadi laptopnya harus dibuktikan lagi sebelum diberi kunci masuk. */
    static synchronized void watch(Context c) {
        if (watching) return;
        watching = true;
        c.getApplicationContext().getSystemService(android.net.ConnectivityManager.class).registerDefaultNetworkCallback(new android.net.ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(android.net.Network n) { base = ""; failed = 0; Runnable r = moved; if (r != null) r.run(); }
        });
    }

    static volatile Runnable moved;

    /** Sambungan mentah ke laptop, dipakai untuk mengalirkan gambar, video, dan unduhan tanpa menampungnya di memori. */
    static HttpURLConnection open(Context c, String url, String method, int timeout) throws IOException {
        HttpURLConnection h = (HttpURLConnection) new URL(url).openConnection();
        h.setInstanceFollowRedirects(false);      // kunci masuk tidak boleh ikut dialihkan ke alamat lain
        h.setConnectTimeout(url.startsWith("http:") ? 3000 : 9000);
        h.setReadTimeout(timeout);
        h.setRequestMethod(method);
        h.setUseCaches(false);
        h.setRequestProperty("User-Agent", agent());
        h.setRequestProperty("x-satpam", "1");
        h.setRequestProperty("Accept-Encoding", "identity");
        if (!token(c).isEmpty()) h.setRequestProperty("Cookie", "satpam=" + token(c));
        return h;
    }

    // ---------------------------------------------------------------- kirim
    static Answer http(String url, String method, String tok, byte[] body, String type, int timeout) {
        Answer a = new Answer();
        HttpURLConnection h = null;
        try {
            h = (HttpURLConnection) new URL(url).openConnection();
            h.setInstanceFollowRedirects(false);
            h.setConnectTimeout(Math.min(timeout, 8000));
            h.setReadTimeout(timeout);
            h.setRequestMethod(method);
            h.setUseCaches(false);
            h.setRequestProperty("User-Agent", agent());
            h.setRequestProperty("x-satpam", "1");
            if (!tok.isEmpty()) h.setRequestProperty("Cookie", "satpam=" + tok);
            if (body != null) {
                h.setDoOutput(true);
                h.setRequestProperty("Content-Type", type);
                h.setFixedLengthStreamingMode(body.length);
                h.getOutputStream().write(body);
            }
            a.code = h.getResponseCode();
            try (InputStream in = a.code >= 400 ? h.getErrorStream() : h.getInputStream()) { if (in != null) a.raw = read(in); }
        } catch (IOException | RuntimeException e) {
            if (a.raw.length == 0) a.code = 0;
        } finally {
            if (h != null) h.disconnect();
        }
        return a;
    }

    static byte[] read(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] b = new byte[16384];
        for (int n; (n = in.read(b)) > 0; ) {
            out.write(b, 0, n);
            if (out.size() > 30_000_000) throw new IOException("terlalu besar");
        }
        return out.toByteArray();
    }

    /** Perintah ke laptop. Bila alamat yang dipakai tidak menjawab, dicari yang lain lalu dicoba sekali lagi. Jangan dipanggil dari layar utama. */
    static Answer call(Context c, String path, String method, JSONObject d, int timeout) {
        byte[] raw = method.equals("GET") ? null : (d == null ? "{}" : d.toString()).getBytes(StandardCharsets.UTF_8);
        return call(c, path, method, raw, "application/json", timeout);
    }

    static Answer call(Context c, String path, String method, byte[] raw, String type, int timeout) {
        if (base.isEmpty() && find(c).isEmpty()) return new Answer();
        String used = base;
        Answer a = http(used + path, method, token(c), raw, type, timeout);
        // Hanya pertanyaan yang diulang sendiri. Perintah bisa saja sudah sampai walau jawabannya hilang.
        if (a.code == 0 && method.equals("GET") && !find(c).isEmpty() && !base.equals(used)) a = http(base + path, method, token(c), raw, type, timeout);
        return a;
    }

    // ---------------------------------------------------------------- laporan ke Telegram
    /** Disimpan dulu di HP, dikirim begitu laptop terjangkau. Perintah ke server tidak perlu lewat sini karena sudah dilaporkan server. */
    static void told(Context c, String what, String value, String result) {
        Context x = c.getApplicationContext();
        long at = System.currentTimeMillis();
        REPORT.execute(() -> {
            try {
                JSONArray q = new JSONArray(prefs(x).getString("lapor", "[]"));
                q.put(new JSONObject().put("what", what).put("value", value).put("result", result).put("at", at / 1000.0));
                while (q.length() > 400) q.remove(0);
                prefs(x).edit().putString("lapor", q.toString()).commit();
            } catch (JSONException ignored) { }
            flush(x);
        });
    }

    static void tellWaiting(Context c) {
        Context x = c.getApplicationContext();
        REPORT.execute(() -> flush(x));
    }

    private static void flush(Context c) {
        if (token(c).isEmpty()) return;
        try {
            JSONArray q = new JSONArray(prefs(c).getString("lapor", "[]"));
            while (q.length() > 0) {
                JSONArray part = new JSONArray();      // laptop menerima paling banyak 100 sekali kirim
                for (int i = 0; i < q.length() && i < 100; i++) part.put(q.get(i));
                Answer a = ready(c).isEmpty() ? new Answer() : call(c, "/api/activity", "POST", new JSONObject().put("items", part), 15000);
                int sent = a.ok() ? part.length() : a.code == 0 ? Darurat.report(c, part) : 0;
                for (int i = 0; i < sent; i++) q.remove(0);
                if (sent > 0) prefs(c).edit().putString("lapor", q.toString()).commit();      // yang sudah sampai tidak dikirim lagi walau sisanya gagal
                if (sent < part.length()) return;
            }
        } catch (JSONException ignored) { }
    }

    // ---------------------------------------------------------------- sandi
    static String nonce() {
        byte[] b = new byte[16];
        new SecureRandom().nextBytes(b);
        return hex(b);
    }

    static byte[] sha(String s) { return shaOf(s.getBytes(StandardCharsets.UTF_8)); }

    static byte[] shaOf(byte[] b) {
        try { return MessageDigest.getInstance("SHA-256").digest(b); } catch (Exception e) { throw new IllegalStateException(e); }
    }

    private static String hmac(String key, String text) {
        try {
            Mac m = Mac.getInstance("HmacSHA256");
            m.init(new SecretKeySpec(key.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            return hex(m.doFinal(text.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(String.format("%02x", x));
        return s.toString();
    }
}
