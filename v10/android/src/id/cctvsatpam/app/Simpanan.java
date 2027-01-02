package id.cctvsatpam.app;

import android.content.Context;
import android.net.ConnectivityManager;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

/** Salinan data di HP supaya aplikasi tetap berisi saat laptop mati: kejadian, foto, klip penting, dan ringkasan. Dihapus saat keluar. */
final class Simpanan {
    private static final Pattern KEEP = Pattern.compile("/api/(me|state|today|events|command|recordings|stats|accuracy|heat|heat\\.jpg|settings|people|check|app/info|incidents/[^/?]+|media/[^/?]+/photo|faces/\\d+\\.jpg)(\\?.*)?");
    private static final Pattern CLIP = Pattern.compile("/api/media/[^/?]+/clip");
    private static final long MAX = 300_000_000;
    private static volatile boolean busy;

    private Simpanan() { }

    static boolean keeps(String path) { return KEEP.matcher(path).matches() && !path.contains("dl=1"); }

    static boolean clip(String path) { return CLIP.matcher(path).matches(); }

    private static File dir(Context c) {
        File d = new File(c.getNoBackupFilesDir(), "simpanan");
        d.mkdirs();
        return d;
    }

    static File file(Context c, String path) { return new File(dir(c), Net.hex(Net.sha(path.replaceAll("[?&]t=\\d+", ""))).substring(0, 40)); }

    static void put(Context c, String path, byte[] raw) {
        if (!wanted(c)) return;
        File f = file(c, path), t = new File(f.getPath() + "." + Thread.currentThread().getId());
        try {
            Files.write(t.toPath(), raw);
            if (!t.renameTo(f)) t.delete();
        } catch (IOException e) {
            t.delete();
            Log.w("cctv", "salinan tidak tersimpan", e);
        }
    }

    /** Isi terakhir yang pernah diterima. Daftar kejadian dan pencarian dijawab dari daftar besar yang disalin berkala. */
    static byte[] get(Context c, String path) {
        File f = file(c, path);
        try {
            if (path.startsWith("/api/events?") || path.startsWith("/api/search?")) {
                byte[] all = read(file(c, "/api/events?limit=300"));
                if (all != null) return pick(new JSONObject(new String(all, StandardCharsets.UTF_8)), android.net.Uri.parse("http://x" + path)).toString().getBytes(StandardCharsets.UTF_8);
            }
            return read(f);
        } catch (IOException | JSONException e) {
            return null;
        }
    }

    static long age(Context c, String path) {
        File f = file(c, path);
        return f.isFile() ? f.lastModified() : file(c, "/api/events?limit=300").lastModified();
    }

    private static byte[] read(File f) throws IOException { return f.isFile() ? Files.readAllBytes(f.toPath()) : null; }

    static JSONObject pick(JSONObject all, android.net.Uri u) throws JSONException {
        String kind = or(u.getQueryParameter("kind")), level = or(u.getQueryParameter("level")), q = or(u.getQueryParameter("q")).toLowerCase(Locale.ROOT).trim();
        double before = num(u.getQueryParameter("before")), start = num(u.getQueryParameter("start")), end = num(u.getQueryParameter("end"));
        boolean star = "1".equals(u.getQueryParameter("starred"));
        int limit = (int) num(u.getQueryParameter("limit"));
        JSONArray in = all.optJSONArray("items"), out = new JSONArray();
        for (int i = 0; in != null && i < in.length() && out.length() < (limit > 0 ? limit : 40); i++) {
            JSONObject e = in.getJSONObject(i);
            double at = e.optDouble("start");
            if ((before > 0 && at >= before) || (start > 0 && at < start) || (end > 0 && at >= end) || (!kind.isEmpty() && !kind.equals(e.optString("kind"))) || (level.equals("penting") && "normal".equals(e.optString("level"))) || (star && e.optInt("starred") == 0)) continue;
            String words = (e.optString("label") + " " + e.optString("who") + " " + e.optString("text") + " " + e.optString("plate") + " " + e.optString("note")).toLowerCase(Locale.ROOT);
            boolean hit = true;
            for (String w : q.split("\\s+")) hit &= words.contains(w);
            if (hit) out.put(e);
        }
        return new JSONObject().put("items", out).put("meant", q.isEmpty() ? "" : "salinan di HP ini saja");
    }

    private static String or(String s) { return s == null ? "" : s; }

    private static double num(String s) {
        try { return s == null ? 0 : Double.parseDouble(s); } catch (NumberFormatException e) { return 0; }
    }

    static boolean wanted(Context c) { return Net.prefs(c).getBoolean("simpanan", true) && !Net.token(c).isEmpty(); }

    /** Dipanggil berkala oleh penjaga. Klip hanya diambil lewat Wi-Fi supaya kuota tidak habis. */
    static void sync(Context c, boolean now) {
        long last = Net.prefs(c).getLong("disalin", 0);
        if (busy || !wanted(c) || (!now && System.currentTimeMillis() - last < 20 * 60_000)) return;
        busy = true;
        try {
            for (String p : new String[]{"/api/me", "/api/state", "/api/today", "/api/recordings?day=", "/api/stats?days=7", "/api/command?days=7", "/api/accuracy", "/api/app/info"}) grab(c, p);
            byte[] raw = grab(c, "/api/events?limit=300");
            if (raw == null) return;
            JSONArray all = new JSONObject(new String(raw, StandardCharsets.UTF_8)).optJSONArray("items");
            boolean free = !c.getSystemService(ConnectivityManager.class).isActiveNetworkMetered();
            int photos = 0, clips = 0;
            for (int i = 0; all != null && i < all.length() && Net.token(c).length() > 0; i++) {
                JSONObject e = all.getJSONObject(i);
                String m = "/api/media/" + e.optString("id") + "/";
                boolean big = !"normal".equals(e.optString("level")) || e.optInt("starred") > 0;
                if (!e.optString("photo").isEmpty() && photos < (free ? 200 : 30) && !e.isNull("photo")) { photos++; if (!file(c, m + "photo").isFile()) grab(c, m + "photo"); }
                if (free && big && !e.optString("clip").isEmpty() && !e.isNull("clip") && clips < 20) { clips++; if (!file(c, m + "clip").isFile()) stream(c, m + "clip"); }
            }
            tidy(c);
            Net.prefs(c).edit().putLong("disalin", System.currentTimeMillis()).apply();
        } catch (JSONException | RuntimeException e) {
            Log.w("cctv", "salinan", e);
        } finally {
            busy = false;
        }
    }

    private static byte[] grab(Context c, String path) {
        String b = Net.ready(c);
        if (b.isEmpty()) return null;
        HttpURLConnection h = null;
        try {
            h = Net.open(c, b + path, "GET", 20000);
            h.setRequestProperty("x-satpam-salinan", "1");      // bukan tontonan orang, jadi tidak dilaporkan sebagai tontonan
            if (h.getResponseCode() != 200) return null;
            byte[] raw;
            try (InputStream in = h.getInputStream()) { raw = Net.read(in); }
            put(c, path, raw);
            return raw;
        } catch (IOException e) {
            return null;
        } finally {
            if (h != null) h.disconnect();
        }
    }

    private static void stream(Context c, String path) {
        String b = Net.ready(c);
        if (b.isEmpty()) return;
        File f = file(c, path), t = new File(f.getPath() + ".unduh");
        HttpURLConnection h = null;
        try {
            h = Net.open(c, b + path, "GET", 30000);
            h.setRequestProperty("x-satpam-salinan", "1");
            if (h.getResponseCode() != 200 || h.getContentLength() > 40_000_000) return;
            try (InputStream in = new BufferedInputStream(h.getInputStream()); OutputStream o = new FileOutputStream(t)) { pour(in, o); }
            if (h.getContentLength() >= 0 && t.length() != h.getContentLength()) throw new IOException("terpotong");
            if (!t.renameTo(f)) t.delete();
        } catch (IOException e) {
            t.delete();
        } finally {
            if (h != null) h.disconnect();
        }
    }

    static void pour(InputStream in, OutputStream o) throws IOException {
        byte[] b = new byte[32768];
        for (int n; (n = in.read(b)) > 0; ) o.write(b, 0, n);
    }

    private static void tidy(Context c) {
        File[] all = dir(c).listFiles();
        if (all == null) return;
        Map<File, Long> at = new HashMap<>();      // dicatat dulu: waktu yang berubah selagi diurutkan membuat aplikasi berhenti
        for (File f : all) at.put(f, f.lastModified());
        Arrays.sort(all, (a, b) -> Long.compare(at.get(b), at.get(a)));
        long sum = 0;
        for (File f : all) {
            sum += f.length();
            if (sum > MAX || System.currentTimeMillis() - f.lastModified() > 30L * 86400_000) f.delete();
        }
    }

    /** {files, bytes, at} untuk ditampilkan di pengaturan. */
    static JSONObject info(Context c) throws JSONException {
        long sum = 0;
        File[] all = dir(c).listFiles();
        for (File f : all == null ? new File[0] : all) sum += f.length();
        return new JSONObject().put("bytes", sum).put("at", Net.prefs(c).getLong("disalin", 0) / 1000);
    }

    static void clear(Context c) {
        File[] all = dir(c).listFiles();
        for (File f : all == null ? new File[0] : all) f.delete();
        Net.prefs(c).edit().remove("disalin").apply();
    }
}
