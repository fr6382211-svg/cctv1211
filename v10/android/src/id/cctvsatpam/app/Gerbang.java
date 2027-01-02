package id.cctvsatpam.app;

import android.content.Context;
import android.util.Log;
import android.webkit.CookieManager;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;

/**
 * Pintu di dalam HP sendiri (127.0.0.1). Tampilannya diambil dari dalam aplikasi, jadi tetap terbuka walau laptop mati.
 * Permintaan data diteruskan ke laptop yang sudah terbukti, dan bila laptop tidak terjangkau dijawab dari salinan di HP.
 * Aplikasi lain di HP ini tidak bisa masuk karena tidak punya kunci acak yang dibuat tiap kali aplikasi menyala.
 */
final class Gerbang {
    interface Hp { JSONObject ask(String what, JSONObject d, byte[] raw) throws Exception; }

    static final String SECRET = Net.nonce() + Net.nonce();
    static volatile Hp hp;
    private static ServerSocket door;
    private static String origin = "";

    private Gerbang() { }

    static synchronized String open(Context ctx) throws IOException {
        Context c = ctx.getApplicationContext();
        if (door == null || door.isClosed()) {
            InetAddress here = InetAddress.getByAddress(new byte[]{127, 0, 0, 1});
            try { door = new ServerSocket(38417, 64, here); } catch (IOException e) { door = new ServerSocket(0, 64, here); }
            origin = "http://127.0.0.1:" + door.getLocalPort();
            ServerSocket d = door;
            Thread t = new Thread(() -> {
                while (!d.isClosed()) {
                    try { Socket s = d.accept(); Net.BACK.execute(() -> serve(c, s)); } catch (IOException e) { Log.w("cctv", "pintu", e); }
                }
            }, "pintu");
            t.setDaemon(true);
            t.start();
        }
        return origin;
    }

    /** Kunci untuk halaman di dalam aplikasi. */
    static void allow() { CookieManager.getInstance().setCookie(origin, "gerbang=" + SECRET + "; Path=/; HttpOnly; SameSite=Strict"); }

    // ---------------------------------------------------------------- satu permintaan
    private static final class Ask {
        String method = "", path = "";
        final Map<String, String> head = new TreeMap<>(String.CASE_INSENSITIVE_ORDER);
        byte[] body = new byte[0];

        String plain() { return path.split("\\?")[0]; }

        String query(String k) {
            int i = path.indexOf('?');
            if (i >= 0) for (String p : path.substring(i + 1).split("&")) if (p.startsWith(k + "=")) try { return URLDecoder.decode(p.substring(k.length() + 1), "UTF-8"); } catch (IOException | IllegalArgumentException e) { return ""; }
            return "";
        }
    }

    private static void serve(Context c, Socket s) {
        try (Socket x = s) {
            x.setSoTimeout(30000);
            x.setTcpNoDelay(true);
            InputStream in = new BufferedInputStream(x.getInputStream());
            OutputStream out = x.getOutputStream();
            Ask a = read(in);
            if (a == null) return;
            if (!origin.equals("http://" + a.head.get("Host")) || !cookie(a).equals(SECRET)) { text(out, 403, "{\"detail\":\"Hanya untuk aplikasi CCTV Satpam\"}"); return; }
            try {
                if (a.plain().startsWith("/hp/")) phone(a, out);
                else if (a.plain().startsWith("/api/")) pass(c, a, out);
                else asset(c, a.plain(), out);
            } catch (JSONException | RuntimeException e) {
                Log.w("cctv", "pintu " + a.plain(), e);
                text(out, 500, "{\"detail\":\"Aplikasi gagal menjalankan perintah itu\"}");
            }
        } catch (IOException ignored) {      // halaman menutup sambungannya
        }
    }

    private static Ask read(InputStream in) throws IOException {
        ByteArrayOutputStream h = new ByteArrayOutputStream();
        int four = 0;
        while (four != 0x0D0A0D0A) {
            int b = in.read();
            if (b < 0 || h.size() > 65536) return null;
            h.write(b);
            four = four << 8 | b;
        }
        String[] l = h.toString("ISO-8859-1").split("\r\n"), first = l[0].split(" ");
        if (first.length < 3 || !first[1].startsWith("/")) return null;
        Ask a = new Ask();
        a.method = first[0];
        a.path = first[1];
        for (int i = 1; i < l.length; i++) { int k = l[i].indexOf(':'); if (k > 0) a.head.put(l[i].substring(0, k).trim(), l[i].substring(k + 1).trim()); }
        int size = 0;
        try { size = Integer.parseInt(a.head.getOrDefault("Content-Length", "0")); } catch (NumberFormatException ignored) { }
        if (size < 0 || size > 80_000_000) return null;
        a.body = new byte[size];
        for (int n = 0; n < size; ) { int k = in.read(a.body, n, size - n); if (k < 0) return null; n += k; }
        return a;
    }

    private static String cookie(Ask a) {
        for (String p : a.head.getOrDefault("Cookie", "").split(";")) if (p.trim().startsWith("gerbang=")) return p.trim().substring(8);
        return "";
    }

    private static void head(OutputStream out, int code, Map<String, String> h) throws IOException {
        StringBuilder s = new StringBuilder("HTTP/1.1 " + code + " X\r\nConnection: close\r\nX-Content-Type-Options: nosniff\r\n");
        for (Map.Entry<String, String> e : h.entrySet()) s.append(e.getKey()).append(": ").append(e.getValue().replaceAll("[\r\n]", " ")).append("\r\n");
        out.write(s.append("\r\n").toString().getBytes(StandardCharsets.ISO_8859_1));
    }

    private static void send(OutputStream out, int code, String type, byte[] raw, String saved) throws IOException {
        Map<String, String> h = new HashMap<>();
        h.put("Content-Type", type);
        h.put("Content-Length", String.valueOf(raw.length));
        h.put("Cache-Control", "no-store");
        if (!saved.isEmpty()) h.put("X-Simpanan", saved);
        head(out, code, h);
        out.write(raw);
        out.flush();
    }

    private static void text(OutputStream out, int code, String json) throws IOException { send(out, code, "application/json", json.getBytes(StandardCharsets.UTF_8), ""); }

    // ---------------------------------------------------------------- tampilan
    private static void asset(Context c, String path, OutputStream out) throws IOException {
        String n = path.equals("/") ? "index.html" : path.substring(1);
        byte[] raw = n.matches("[\\w.-]+") ? Tampilan.read(c, n) : null;
        if (raw == null) { send(out, 404, "text/plain", new byte[0], ""); return; }
        String e = n.substring(n.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT);
        Map<String, String> h = new HashMap<>();
        h.put("Content-Type", e.equals("html") ? "text/html; charset=utf-8" : e.equals("js") ? "text/javascript; charset=utf-8" : e.equals("css") ? "text/css; charset=utf-8" : e.equals("svg") ? "image/svg+xml" : e.equals("ttf") ? "font/ttf" : e.equals("webp") ? "image/webp" : "application/octet-stream");
        h.put("Content-Length", String.valueOf(raw.length));
        h.put("Cache-Control", "no-cache");
        h.put("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'");
        head(out, 200, h);
        out.write(raw);
        out.flush();
    }

    // ---------------------------------------------------------------- kemampuan HP
    private static void phone(Ask a, OutputStream out) throws IOException, JSONException {
        Hp h = hp;
        JSONObject d = a.head.getOrDefault("Content-Type", "").startsWith("application/json") && a.body.length > 0 ? new JSONObject(new String(a.body, StandardCharsets.UTF_8)) : new JSONObject();
        for (String k : new String[]{"name", "do", "type"}) if (!d.has(k) && !a.query(k).isEmpty()) d.put(k, a.query(k));
        if (h == null) { text(out, 503, "{\"detail\":\"Buka aplikasinya dulu\"}"); return; }
        try {
            JSONObject r = h.ask(a.plain().substring(4), d, a.body);
            text(out, r.has("detail") ? 409 : 200, r.toString());
        } catch (IOException e) {
            text(out, 409, new JSONObject().put("detail", "Gagal: " + e.getMessage()).toString());
        } catch (Exception e) {
            Log.w("cctv", a.plain(), e);
            text(out, 500, "{\"detail\":\"HP ini tidak bisa menjalankannya\"}");
        }
    }

    // ---------------------------------------------------------------- diteruskan ke laptop
    private static void pass(Context c, Ask a, OutputStream out) throws IOException {
        boolean get = a.method.equals("GET"), keeps = get && Simpanan.keeps(a.path), live = a.plain().startsWith("/api/live");
        if (get && Simpanan.clip(a.plain()) && Simpanan.file(c, a.plain()).isFile() && !"1".equals(a.query("dl"))) { ranged(a, Simpanan.file(c, a.plain()), out); told(c, a); return; }
        for (int attempt = 0; attempt < 2; attempt++) {
            String base = Net.ready(c);
            if (base.isEmpty()) break;
            HttpURLConnection h = null;
            int code;
            try {
                h = Net.open(c, base + a.path, a.method, live && get && !a.plain().endsWith(".jpg") ? 30000 : 200000);
                for (String k : new String[]{"Range", "Content-Type", "Accept"}) if (a.head.containsKey(k)) h.setRequestProperty(k, a.head.get(k));
                if (!get) {
                    h.setDoOutput(true);
                    h.setFixedLengthStreamingMode(a.body.length);
                    h.getOutputStream().write(a.body);
                }
                code = h.getResponseCode();
            } catch (IOException e) {
                if (h != null) h.disconnect();
                Net.lost(base);
                if (get) continue;      // hanya pertanyaan yang diulang: perintah bisa saja sudah sampai
                text(out, 503, "{\"detail\":\"Laptop CCTV tidak terjangkau. Belum pasti perintah itu sampai.\"}");
                return;
            }
            try { answer(c, a, h, code, keeps, out); } finally { h.disconnect(); }
            return;
        }
        byte[] old = (keeps || get && a.path.startsWith("/api/search?")) && Simpanan.wanted(c) ? Simpanan.get(c, a.path) : null;
        if (old != null) { send(out, 200, a.plain().matches(".*(photo|\\.jpg)") ? "image/jpeg" : "application/json", old, String.valueOf(Simpanan.age(c, a.path) / 1000)); return; }
        text(out, 503, get ? "{\"detail\":\"Laptop CCTV tidak terjangkau, dan bagian ini belum punya salinan di HP.\"}" : "{\"detail\":\"Laptop CCTV tidak terjangkau, jadi perintah ini belum bisa dijalankan.\"}");
    }

    private static void told(Context c, Ask a) {
        String r = a.head.getOrDefault("Range", "bytes=0-");
        if (r.startsWith("bytes=0-")) Net.told(c, "kejadian", "klip " + a.plain().split("/")[3], "diputar dari salinan di HP");
    }

    private static void answer(Context c, Ask a, HttpURLConnection h, int code, boolean keeps, OutputStream out) throws IOException {
        Map<String, String> pass = new HashMap<>();
        for (String k : new String[]{"Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Content-Disposition", "Cache-Control"}) if (h.getHeaderField(k) != null) pass.put(k, h.getHeaderField(k));
        signing(c, a, h, code);
        InputStream in = code >= 400 ? h.getErrorStream() : h.getInputStream();
        if (keeps && code == 200 && in != null) {
            byte[] raw;
            try (InputStream x = in) { raw = Net.read(x); }
            Simpanan.put(c, a.path, raw);
            pass.put("Content-Length", String.valueOf(raw.length));
            head(out, code, pass);
            out.write(raw);
        } else {
            if (in == null) pass.put("Content-Length", "0");
            head(out, code, pass);
            if (in != null) try (InputStream x = in) {
                byte[] b = new byte[16384];
                for (int n; (n = x.read(b)) > 0; ) { out.write(b, 0, n); out.flush(); }
            }
        }
        out.flush();
    }

    /** Masuk dan keluar terlihat dari jawaban laptop. Kuncinya disimpan aplikasi dan tidak diteruskan ke halaman. */
    private static void signing(Context c, Ask a, HttpURLConnection h, int code) {
        if (a.plain().equals("/api/logout") && code == 200) { out(c); return; }
        if (!a.plain().matches("/api/(login|pair|telegram)") || code != 200) return;
        List<String> jar = h.getHeaderFields().get("Set-Cookie");
        if (jar == null) jar = h.getHeaderFields().get("set-cookie");
        for (String s : jar == null ? new java.util.ArrayList<String>() : jar) if (s.startsWith("satpam=")) {
            Net.token(c, s.substring(7).split(";")[0].replace("\"", ""));
            Net.BACK.execute(() -> { Net.tellWaiting(c); Main.learn(c); Jaga.start(c); Simpanan.sync(c, true); });
        }
    }

    static void out(Context c) {
        Jaga.stop(c);
        Net.token(c, "");
        Darurat.clear(c);
        Simpanan.clear(c);
    }

    /** Klip yang sudah ada di HP, dengan potongan yang diminta pemutar. */
    private static void ranged(Ask a, File f, OutputStream out) throws IOException {
        long size = f.length(), from = 0, to = size - 1;
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("bytes=(\\d*)-(\\d*)").matcher(a.head.getOrDefault("Range", ""));
        boolean part = m.matches() && !(m.group(1) + m.group(2)).isEmpty();
        if (part) {
            if (m.group(1).isEmpty()) from = Math.max(0, size - Long.parseLong(m.group(2)));
            else { from = Long.parseLong(m.group(1)); if (!m.group(2).isEmpty()) to = Math.min(to, Long.parseLong(m.group(2))); }
            if (from > to) { Map<String, String> h = new HashMap<>(); h.put("Content-Range", "bytes */" + size); h.put("Content-Length", "0"); head(out, 416, h); return; }
        }
        Map<String, String> h = new HashMap<>();
        h.put("Content-Type", "video/mp4");
        h.put("Accept-Ranges", "bytes");
        h.put("Content-Length", String.valueOf(to - from + 1));
        if (part) h.put("Content-Range", "bytes " + from + "-" + to + "/" + size);
        head(out, part ? 206 : 200, h);
        try (RandomAccessFile r = new RandomAccessFile(f, "r")) {
            r.seek(from);
            byte[] b = new byte[32768];
            for (long left = to - from + 1; left > 0; ) { int n = r.read(b, 0, (int) Math.min(b.length, left)); if (n < 0) break; out.write(b, 0, n); left -= n; }
        }
        out.flush();
    }
}
