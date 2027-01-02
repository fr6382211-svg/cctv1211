package id.cctvsatpam.app;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.net.URL;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Bekal untuk saat laptop mati: alamat kamera dan bot Telegram, disandikan dengan kunci yang tidak bisa keluar dari HP ini. */
final class Darurat {
    private static final String[] PATHS = {"/h264_stream", "/h264/ch1/main/av_stream", "/Streaming/Channels/101", "/live", "/stream1"};
    static SecretKey forTest;

    private Darurat() { }

    // ---------------------------------------------------------------- bekal
    private static SecretKey key() throws GeneralSecurityException, IOException {
        if (forTest != null) return forTest;
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if (ks.containsAlias("bekal")) return (SecretKey) ks.getKey("bekal", null);
        KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        g.init(new KeyGenParameterSpec.Builder("bekal", KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT).setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return g.generateKey();
    }

    static boolean save(Context c, JSONObject d) {
        try {
            Cipher x = Cipher.getInstance("AES/GCM/NoPadding");
            x.init(Cipher.ENCRYPT_MODE, key());
            byte[] raw = x.doFinal(d.toString().getBytes(StandardCharsets.UTF_8));
            return Net.prefs(c).edit().putString("bekal", Base64.encodeToString(x.getIV(), Base64.NO_WRAP) + ":" + Base64.encodeToString(raw, Base64.NO_WRAP)).commit();
        } catch (GeneralSecurityException | IOException e) {
            Log.w("cctv", "bekal tidak tersimpan", e);
            return false;
        }
    }

    static JSONObject load(Context c) {
        String s = Net.prefs(c).getString("bekal", "");
        if (s.isEmpty()) return new JSONObject();
        try {
            Cipher x = Cipher.getInstance("AES/GCM/NoPadding");
            x.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, Base64.decode(s.split(":")[0], Base64.NO_WRAP)));
            return new JSONObject(new String(x.doFinal(Base64.decode(s.split(":")[1], Base64.NO_WRAP)), StandardCharsets.UTF_8));
        } catch (Exception e) {
            Log.w("cctv", "bekal tidak terbaca", e);
            return new JSONObject();
        }
    }

    static boolean has(Context c) { return !load(c).optString("rtsp").isEmpty(); }

    static void clear(Context c) { Net.prefs(c).edit().remove("bekal").commit(); }

    /** Diambil dari laptop, hanya lewat link https supaya password kamera tidak lewat Wi-Fi tanpa sandi. Mengembalikan kalimat gagal, atau kosong. */
    static String fetch(Context c) throws JSONException {
        String u = "";
        for (String s : Net.known(c)) if (s.startsWith("https:") && Net.check(c, s, 9000) == 2) { u = s; break; }
        if (u.isEmpty()) return "Link luar rumah sedang tidak menjawab. Coba lagi nanti, atau isi kameranya sendiri di bawah.";
        Net.Answer a = Net.http(u + "/api/app/bekal", "POST", Net.token(c), "{}".getBytes(StandardCharsets.UTF_8), "application/json", 20000);
        if (!a.ok()) return a.text();
        JSONObject d = a.json();
        if (d.optString("rtsp").isEmpty()) return "Kamera belum diatur di laptop";
        return save(c, d) ? "" : "HP ini tidak bisa menyimpan data rahasia dengan aman";
    }

    // ---------------------------------------------------------------- Telegram langsung dari HP
    /** Laptop mati: laporan aktivitas dikirim HP sendiri ke chat yang sama. Mengembalikan berapa yang sudah sampai. */
    static int report(Context c, JSONArray q) {
        String head = "🧾 Aktivitas di HP (laptop CCTV sedang tidak terjangkau)\nPerangkat: " + Net.phone();
        StringBuilder s = new StringBuilder(head);
        int sent = 0;
        SimpleDateFormat f = new SimpleDateFormat("HH.mm.ss", Locale.ROOT);
        for (int i = 0; i < q.length(); i++) {
            JSONObject x = q.optJSONObject(i);
            if (x == null) continue;
            StringBuilder l = new StringBuilder();
            l.append("\n• ").append(f.format(new Date((long) (x.optDouble("at") * 1000)))).append(' ').append(x.optString("what")).append(x.optString("value").isEmpty() ? "" : ": " + x.optString("value")).append(x.optString("result").isEmpty() ? "" : " → " + x.optString("result"));
            if (l.length() > 600) l.setLength(600);
            if (s.length() + l.length() > 3800) {      // batas satu pesan Telegram
                if (!telegram(c, s.toString(), null)) return sent;
                sent = i;
                s = new StringBuilder(head);
            }
            s.append(l);
        }
        return s.length() == head.length() || telegram(c, s.toString(), null) ? q.length() : sent;
    }

    static boolean telegram(Context c, String text, byte[] photo) {
        JSONObject d = load(c);
        String tok = d.optString("telegram_token"), chat = d.optString("telegram_chat");
        if (!tok.matches("\\d+:[\\w-]{20,80}") || chat.isEmpty()) return false;
        HttpURLConnection h = null;
        try {
            String b = "cctv" + Net.nonce();
            ByteArrayOutputStream o = new ByteArrayOutputStream();
            part(o, b, "chat_id", chat);
            part(o, b, photo == null ? "text" : "caption", text.length() > (photo == null ? 4000 : 1000) ? text.substring(0, photo == null ? 4000 : 1000) : text);
            if (photo != null) {
                o.write(("--" + b + "\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"cctv.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n").getBytes(StandardCharsets.UTF_8));
                o.write(photo);
                o.write("\r\n".getBytes(StandardCharsets.UTF_8));
            }
            o.write(("--" + b + "--\r\n").getBytes(StandardCharsets.UTF_8));
            h = (HttpURLConnection) new URL(telegramHost + "/bot" + tok + (photo == null ? "/sendMessage" : "/sendPhoto")).openConnection();
            h.setConnectTimeout(10000);
            h.setReadTimeout(30000);
            h.setDoOutput(true);
            h.setRequestProperty("Content-Type", "multipart/form-data; boundary=" + b);
            h.setFixedLengthStreamingMode(o.size());
            h.getOutputStream().write(o.toByteArray());
            return h.getResponseCode() == 200;
        } catch (IOException e) {
            return false;
        } finally {
            if (h != null) h.disconnect();
        }
    }

    static String telegramHost = "https://api.telegram.org";

    private static void part(ByteArrayOutputStream o, String b, String k, String v) throws IOException {
        o.write(("--" + b + "\r\nContent-Disposition: form-data; name=\"" + k + "\"\r\n\r\n" + v + "\r\n").getBytes(StandardCharsets.UTF_8));
    }

    // ---------------------------------------------------------------- kamera langsung
    static final class Cam {
        String host = "", user = "admin", password = "", path = PATHS[0];
        int port = 554;
        boolean guess;      // alamat hasil pencarian: passwordnya tidak dikirim terbuka ke perangkat yang belum tentu kamera

        String url() { return "rtsp://" + host + ":" + port + path; }      // nama dan password diberikan terpisah ke pemutar

        static Cam of(String rtsp) {
            Matcher m = Pattern.compile("rtsp://(?:([^:@/]*)(?::([^@/]*))?@)?([\\w.-]+)(?::(\\d+))?(/.*)?").matcher(rtsp);
            if (!m.matches()) return null;
            Cam k = new Cam();
            try {
                if (m.group(1) != null) k.user = URLDecoder.decode(m.group(1).replace("+", "%2B"), "UTF-8");
                if (m.group(2) != null) k.password = URLDecoder.decode(m.group(2).replace("+", "%2B"), "UTF-8");
            } catch (IOException | IllegalArgumentException e) {
                return null;
            }
            k.host = m.group(3);
            if (m.group(4) != null) k.port = Integer.parseInt(m.group(4));
            if (m.group(5) != null) k.path = m.group(5);
            return k;
        }

        String full() { return "rtsp://" + android.net.Uri.encode(user) + ":" + android.net.Uri.encode(password) + "@" + host + ":" + port + path; }
    }

    /** Tanya kamera apakah alamat dan passwordnya benar. Kosong bila benar. */
    static String probe(Cam k) {
        String uri = k.url(), auth = "";
        try (Socket s = new Socket()) {
            s.connect(new InetSocketAddress(k.host, k.port), 3000);
            s.setSoTimeout(4000);
            for (int seq = 1; seq < 3; seq++) {
                s.getOutputStream().write(("DESCRIBE " + uri + " RTSP/1.0\r\nCSeq: " + seq + "\r\nAccept: application/sdp\r\n" + auth + "\r\n").getBytes(StandardCharsets.UTF_8));
                byte[] b = new byte[4096];
                int n = s.getInputStream().read(b);
                String head = n > 0 ? new String(b, 0, n, StandardCharsets.ISO_8859_1) : "";
                Matcher m = Pattern.compile("^RTSP/1\\.\\d (\\d+)").matcher(head);
                int code = m.find() ? Integer.parseInt(m.group(1)) : 0;
                if (code == 200) return "";
                if (code != 401 || seq == 2) return code == 401 ? "Kode verifikasi kamera salah" : code == 404 ? "Alamat gambar tidak dikenal kamera" : "Kamera menjawab kode " + code;
                String realm = quoted(head, "realm"), nonce = quoted(head, "nonce");
                if (nonce.isEmpty() && k.guess) return "Kamera tidak menjawab";
                auth = nonce.isEmpty() ? "Authorization: Basic " + Base64.encodeToString((k.user + ":" + k.password).getBytes(StandardCharsets.UTF_8), Base64.NO_WRAP) + "\r\n"
                        : "Authorization: Digest username=\"" + k.user + "\", realm=\"" + realm + "\", nonce=\"" + nonce + "\", uri=\"" + uri + "\", response=\"" + md5(md5(k.user + ":" + realm + ":" + k.password) + ":" + nonce + ":" + md5("DESCRIBE:" + uri)) + "\"\r\n";
            }
        } catch (IOException e) {
            return "Kamera tidak menjawab";
        }
        return "Kamera tidak menjawab";
    }

    private static String quoted(String head, String k) {
        Matcher m = Pattern.compile(k + "=\"([^\"]*)\"").matcher(head);
        return m.find() ? m.group(1) : "";
    }

    private static String md5(String s) {
        try { return Net.hex(MessageDigest.getInstance("MD5").digest(s.getBytes(StandardCharsets.UTF_8))); } catch (GeneralSecurityException e) { throw new IllegalStateException(e); }
    }

    /** Perangkat di Wi-Fi ini yang membuka pintu video. */
    static List<String> scan(int port) {
        List<String> found = Collections.synchronizedList(new ArrayList<>());
        ExecutorService pool = Executors.newFixedThreadPool(48);
        try {
            for (NetworkInterface n : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!n.isUp() || n.isLoopback() || n.getName().startsWith("rmnet") || n.getName().startsWith("ccmni")) continue;
                for (InterfaceAddress ia : n.getInterfaceAddresses()) {
                    InetAddress me = ia.getAddress();
                    if (!(me instanceof Inet4Address) || !me.isSiteLocalAddress()) continue;
                    String net = me.getHostAddress().substring(0, me.getHostAddress().lastIndexOf('.') + 1);
                    for (int i = 1; i < 255; i++) {
                        String ip = net + i;
                        pool.execute(() -> { try (Socket s = new Socket()) { s.connect(new InetSocketAddress(ip, port), 700); found.add(ip); } catch (IOException ignored) { } });
                    }
                }
            }
        } catch (IOException ignored) { }
        pool.shutdown();
        try { pool.awaitTermination(12, TimeUnit.SECONDS); } catch (InterruptedException ignored) { }
        pool.shutdownNow();
        return new ArrayList<>(found);
    }

    /** Isi sendiri: alamat boleh kosong, nanti dicari. Mengembalikan kalimat gagal, atau kosong bila tersambung. */
    static String setup(Context c, String host, String user, String password) throws JSONException {
        List<String> hosts = host.isEmpty() ? scan(554) : Collections.singletonList(host);
        if (hosts.isEmpty()) return "Tidak ada kamera yang terlihat. Pastikan HP ini memakai Wi-Fi rumah.";
        String why = "";
        for (String h : hosts) for (String p : PATHS) {
            Cam k = new Cam();
            k.host = h;
            k.user = user.isEmpty() ? "admin" : user;
            k.password = password;
            k.path = p;
            k.guess = host.isEmpty();
            String w = probe(k);
            if (w.isEmpty()) return save(c, load(c).put("rtsp", k.full())) ? "" : "HP ini tidak bisa menyimpan data rahasia dengan aman";
            if (why.isEmpty() || w.startsWith("Kode")) why = w;
            if (!w.startsWith("Alamat")) break;      // password salah atau mati: jalur lain tidak menolong
        }
        return why;
    }

    /** Kamera yang siap dibuka. Bila alamat IP-nya berganti, dicari lagi di Wi-Fi. */
    static Cam find(Context c, StringBuilder why) {
        JSONObject d = load(c);
        Cam k = Cam.of(d.optString("rtsp"));
        if (k == null) { why.append("Kamera belum disiapkan untuk mode ini"); return null; }
        String w = probe(k);
        if (w.isEmpty()) return k;
        for (String h : scan(k.port)) {
            if (h.equals(k.host)) continue;
            Cam n = Cam.of(d.optString("rtsp"));
            n.host = h;
            n.guess = true;
            if (probe(n).isEmpty()) {
                try { save(c, d.put("rtsp", n.full())); } catch (JSONException ignored) { }
                return n;
            }
        }
        why.append(w.equals("Kamera tidak menjawab") ? "Kamera tidak menjawab. HP ini harus memakai Wi-Fi rumah yang sama dengan kamera." : w);
        return null;
    }
}
