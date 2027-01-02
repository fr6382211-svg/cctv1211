package id.cctvsatpam.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.AudioAttributes;
import android.media.RingtoneManager;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** Penjaga yang tetap jalan walau aplikasi ditutup: menunggu kabar dari laptop, lalu membunyikan alarm di HP. */
public class Jaga extends Service {
    static final int TETAP = 1, ALARM = 2, PUTUS = 3;
    private static final long DIAM = 5 * 60_000;      // laptop tidak terjangkau selama ini baru dikabarkan
    private volatile Thread loop;
    private String shown = "";

    static boolean wanted(Context c) { return Net.prefs(c).getBoolean("alarm", true) && !Net.token(c).isEmpty(); }

    static void start(Context c) {
        if (!wanted(c)) return;
        try { c.startForegroundService(new Intent(c, Jaga.class)); } catch (RuntimeException e) { Log.w("cctv", "penjaga belum bisa menyala", e); }
    }

    static void stop(Context c) { c.stopService(new Intent(c, Jaga.class)); }

    static void hush(Context c) { c.getSystemService(NotificationManager.class).cancel(ALARM); }

    static void channels(Context c) {
        NotificationManager m = c.getSystemService(NotificationManager.class);
        NotificationChannel a = new NotificationChannel("tetap", "Penjaga CCTV", NotificationManager.IMPORTANCE_LOW);
        a.setShowBadge(false);
        NotificationChannel b = new NotificationChannel("waspada", "Kejadian waspada", NotificationManager.IMPORTANCE_HIGH);
        NotificationChannel d = new NotificationChannel("bahaya", "Alarm bahaya", NotificationManager.IMPORTANCE_HIGH);
        d.setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM), new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build());
        d.enableVibration(true);
        d.setVibrationPattern(new long[]{0, 600, 300, 600, 300, 900});
        d.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
        for (NotificationChannel x : new NotificationChannel[]{a, b, d}) m.createNotificationChannel(x);
    }

    /** Jam tenang dan "diam dulu" hanya menahan kejadian waspada. Bahaya selalu berbunyi. */
    static boolean quiet(SharedPreferences p, long now) {
        if (now < p.getLong("diam", 0)) return true;
        if (!p.getBoolean("tenang", false)) return false;
        String t = new SimpleDateFormat("HH:mm", Locale.ROOT).format(new Date(now)), a = p.getString("tenang_dari", "22:00"), b = p.getString("tenang_sampai", "06:00");
        return a.compareTo(b) <= 0 ? t.compareTo(a) >= 0 && t.compareTo(b) < 0 : t.compareTo(a) >= 0 || t.compareTo(b) < 0;
    }

    @Override
    public void onCreate() {
        super.onCreate();
        Net.watch(this);
    }

    @Override
    public IBinder onBind(Intent i) { return null; }

    @Override
    public int onStartCommand(Intent i, int flags, int id) {
        channels(this);
        try {
            Notification n = standing(shown.isEmpty() ? "Menyambungkan ke laptop CCTV..." : shown);
            if (Build.VERSION.SDK_INT >= 34) startForeground(TETAP, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE); else startForeground(TETAP, n);
        } catch (RuntimeException e) {
            Log.w("cctv", "penjaga ditolak Android", e);
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!wanted(this)) { stopSelf(); return START_NOT_STICKY; }
        if (i != null && "sirine-mati".equals(i.getAction())) { hush(this); sirenOff(this); }
        if (i != null && "diam".equals(i.getAction())) {
            Net.prefs(this).edit().putLong("diam", System.currentTimeMillis() + 3600_000).apply();
            getSystemService(NotificationManager.class).cancel(i.getIntExtra("nid", 0));
            Net.told(this, "aplikasi", "pemberitahuan waspada di HP", "didiamkan satu jam");
        }
        if (loop == null) { loop = new Thread(this::work, "jaga"); loop.start(); }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        Thread t = loop;
        loop = null;
        if (t != null) t.interrupt();
        super.onDestroy();
    }

    static void sirenOff(Context c) {
        Context x = c.getApplicationContext();
        Net.BACK.execute(() -> {
            Net.Answer a;
            try { a = Net.call(x, "/api/siren", "POST", new JSONObject().put("on", false), 15000); } catch (JSONException e) { return; }
            if (a.code == 0) Net.told(x, "sirine", "matikan", "gagal: laptop tidak terjangkau");
            new android.os.Handler(x.getMainLooper()).post(() -> android.widget.Toast.makeText(x, a.ok() ? "Sirine dimatikan" : a.text(), android.widget.Toast.LENGTH_LONG).show());
        });
    }

    private Notification standing(String text) {
        PendingIntent open = PendingIntent.getActivity(this, 1, new Intent(this, Main.class), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, "tetap").setSmallIcon(R.drawable.tanda).setContentTitle("CCTV dijaga").setContentText(text).setOngoing(true).setShowWhen(false).setContentIntent(open).build();
    }

    private void state(String text) {
        if (text.equals(shown)) return;
        shown = text;
        getSystemService(NotificationManager.class).notify(TETAP, standing(text));
    }

    /** Satu jawaban yang aneh tidak boleh mematikan penjaga. */
    private void work() {
        while (loop == Thread.currentThread()) {
            try {
                listen();
                return;
            } catch (RuntimeException | OutOfMemoryError e) {
                Log.e("cctv", "penjaga bermasalah, dimulai lagi", e);
                try { Thread.sleep(5000); } catch (InterruptedException ignored) { }
            }
        }
    }

    private void listen() {
        SharedPreferences p = Net.prefs(this);
        boolean siren = false, told = false, first = true;
        long lost = 0, pause = 3000;
        while (loop == Thread.currentThread()) {
            Net.Answer a = Net.call(this, "/api/app/feed?since=" + p.getString("sejak", "0") + "&seen=" + p.getString("sudah", "") + "&siren_was=" + (siren ? 1 : 0) + "&wait=" + (first ? 0 : 45), "GET", null, 65000);
            if (loop != Thread.currentThread()) return;
            if (a.code == 401) {
                state("Sesi berakhir. Buka aplikasi untuk masuk lagi.");
                stopForeground(STOP_FOREGROUND_DETACH);
                stopSelf();
                return;
            }
            JSONObject d = a.json();
            if (!a.ok() || !d.has("now")) {
                long now = System.currentTimeMillis();
                if (lost == 0) lost = now;
                state("Laptop CCTV belum terjangkau, dicoba terus");
                if (!told && now - lost > DIAM && online()) {
                    told = true;
                    notice(PUTUS, "waspada", "CCTV tidak terjangkau", "Laptop CCTV tidak menjawab lebih dari 5 menit. Mungkin listrik atau internet di rumah mati." + (Darurat.has(this) ? " Di Wi-Fi rumah, kamera masih bisa dibuka langsung dari aplikasi." : ""), null, "", false, false);
                    Net.told(this, "alarm", "laptop tidak terjangkau lebih dari 5 menit", "pemberitahuan muncul di HP");
                }
                try { Thread.sleep(pause); } catch (InterruptedException e) { continue; }
                pause = Math.min(60000, pause * 2);
                first = true;
                continue;
            }
            if (told) getSystemService(NotificationManager.class).cancel(PUTUS);
            lost = 0;
            pause = 3000;
            told = false;
            first = false;
            if (!p.contains("sejak")) p.edit().putString("sejak", String.valueOf((long) d.optDouble("now"))).apply();      // jam server, supaya jam HP yang meleset tidak berpengaruh
            p.edit().putString("mode", d.optString("mode")).apply();
            state("Tersambung, mode " + d.optString("mode", "normal"));
            boolean rings = d.optBoolean("siren");
            JSONArray items = d.optJSONArray("items");
            boolean hot = false;
            for (int i = 0; items != null && i < items.length(); i++) hot |= event(items.optJSONObject(i), rings, d.optDouble("now"));
            if (rings && !siren && !hot) danger("Sirine CCTV menyala", "Sirine dinyalakan di rumah.", null, "", true);
            if (!rings && siren) hush(this);
            siren = rings;
            Net.tellWaiting(this);
            Net.BACK.execute(() -> Simpanan.sync(this, false));
            Layar.refresh(this, items != null && items.length() > 0);
        }
    }

    private boolean online() {
        android.net.ConnectivityManager m = getSystemService(android.net.ConnectivityManager.class);
        return m.getActiveNetwork() != null;
    }

    /** Mengembalikan true bila alarm berbunyi. */
    private boolean event(JSONObject e, boolean rings, double now) {
        if (e == null) return false;
        SharedPreferences p = Net.prefs(this);
        List<String> seen = new ArrayList<>(Arrays.asList(p.getString("sudah", "").split(",")));
        seen.remove("");
        seen.add(e.optString("key"));
        if (seen.size() > 60) seen = seen.subList(seen.size() - 60, seen.size());
        p.edit().putString("sudah", String.join(",", seen)).apply();
        boolean hot = "bahaya".equals(e.optString("level")), late = now - e.optDouble("start") > 600;
        if (!hot && (p.getBoolean("hanya_bahaya", false) || quiet(p, System.currentTimeMillis()) || Arrays.asList(p.getString("tanpa", "").split(",")).contains(e.optString("kind", "-")))) return false;
        String id = e.optString("id"), when = "Terlihat pukul " + new SimpleDateFormat("HH.mm", Locale.ROOT).format(new Date((long) (e.optDouble("start") * 1000))) + (late ? ", baru diterima HP sekarang" : "");
        Bitmap pic = null;
        if (e.optBoolean("photo")) {
            Net.Answer a = Net.call(this, "/api/media/" + android.net.Uri.encode(id) + "/photo", "GET", null, 10000);
            if (a.ok()) {
                BitmapFactory.Options o = new BitmapFactory.Options();
                o.inSampleSize = a.raw.length > 400_000 ? 2 : 1;
                pic = BitmapFactory.decodeByteArray(a.raw, 0, a.raw.length, o);
            }
        }
        if (hot && !late) { danger("Bahaya: " + e.optString("title"), when, pic, id, rings); return true; }
        notice(1000 + Math.abs(id.hashCode() % 100000), "waspada", (hot ? "Bahaya: " : "Waspada: ") + e.optString("title"), when, pic, id, false, false);
        return false;
    }

    private void danger(String title, String text, Bitmap pic, String id, boolean siren) {
        Bahaya.picture = pic;
        notice(ALARM, "bahaya", title, text, pic, id, true, siren);
        Net.told(this, "alarm", title, "alarm berbunyi di HP");
    }

    private void notice(int nid, String channel, String title, String text, Bitmap pic, String eid, boolean loud, boolean siren) {
        int imm = PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
        Notification.Builder b = new Notification.Builder(this, channel).setSmallIcon(R.drawable.tanda).setColor(loud ? Ui.BAD : Ui.BRAND).setContentTitle(title).setContentText(text).setAutoCancel(true)
                .setContentIntent(PendingIntent.getActivity(this, nid, new Intent(this, Main.class).setAction("lihat").putExtra("eid", eid), imm));
        if (pic != null) b.setLargeIcon(pic).setStyle(new Notification.BigPictureStyle().bigPicture(pic).bigLargeIcon((Bitmap) null));
        if (loud) {
            Intent full = new Intent(this, Bahaya.class).putExtra("title", title).putExtra("text", text).putExtra("siren", siren).putExtra("eid", eid).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            b.setCategory(Notification.CATEGORY_ALARM).setFullScreenIntent(PendingIntent.getActivity(this, nid + 1, full, imm), true).setTimeoutAfter(3 * 60_000);
            if (siren) {
                Notification.Action.Builder off = new Notification.Action.Builder(null, "Matikan sirine", PendingIntent.getService(this, 4, new Intent(this, Jaga.class).setAction("sirine-mati"), imm));
                if (Build.VERSION.SDK_INT >= 31) off.setAuthenticationRequired(true);      // orang yang memegang HP terkunci tidak bisa mematikan sirine
                b.addAction(off.build());
            }
        }
        if (!loud && !eid.isEmpty()) b.addAction(new Notification.Action.Builder(null, "Diam 1 jam", PendingIntent.getService(this, nid, new Intent(this, Jaga.class).setAction("diam").putExtra("nid", nid), imm)).build());
        Notification n = b.build();
        if (loud) n.flags |= Notification.FLAG_INSISTENT;      // bunyi diulang sampai dibuka atau disenyapkan
        getSystemService(NotificationManager.class).notify(nid, n);
    }
}
