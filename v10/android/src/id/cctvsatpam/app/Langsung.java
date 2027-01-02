package id.cctvsatpam.app;

import android.app.Activity;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.media.AudioAttributes;
import android.media.Ringtone;
import android.media.RingtoneManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.TextureView;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.videolan.libvlc.LibVLC;
import org.videolan.libvlc.Media;
import org.videolan.libvlc.MediaPlayer;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Date;
import java.util.Locale;

/** Kamera dibuka langsung dari HP di Wi-Fi rumah, tanpa laptop. Pemutarnya LibVLC, ikut di dalam aplikasi. */
public class Langsung extends Activity implements TextureView.SurfaceTextureListener {
    private final Handler ui = new Handler(Looper.getMainLooper());
    private FrameLayout stage;
    private TextureView screen;
    private LinearLayout page;
    private TextView note, state;
    private Button sound, tape, guard;
    private LibVLC lib;
    private MediaPlayer player;
    private Darurat.Cam cam;
    private boolean here, loud = true, taping, guarding, searching;
    private Ringtone bell;
    private final Gerak motion = new Gerak();
    private long alarmed;
    private volatile long frame;      // kapan gambar terakhir berganti, menurut jam yang tidak bisa dibetulkan orang
    private boolean reported;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        if (Net.prefs(this).getBoolean("kunci", false)) getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        page = Ui.col(this, 0);
        page.setBackgroundColor(Ui.BG);
        LinearLayout top = Ui.col(this, 20);
        Ui.add(top, Ui.text(this, "Kamera tanpa laptop", 24, Ui.INK, true), 0);
        Ui.add(top, state = Ui.text(this, "Mencari kamera di Wi-Fi...", 15, Ui.DIM, false), 4);
        Ui.add(page, top, 0);
        stage = new FrameLayout(this);
        stage.setBackgroundColor(0xFF0D1714);
        screen = new TextureView(this);
        screen.setSurfaceTextureListener(this);
        stage.addView(screen, new FrameLayout.LayoutParams(-1, -1, Gravity.CENTER));
        page.addView(stage);
        LinearLayout low = Ui.col(this, 20);
        LinearLayout row = new LinearLayout(this);
        half(row, sound = Ui.button(this, "Matikan suara", 0, v -> mute()));
        half(row, Ui.button(this, "Simpan foto", 0, v -> photo()));
        Ui.add(low, row, 0);
        Ui.add(low, tape = Ui.button(this, "Rekam ke HP", 0, v -> tape()), 10);
        Ui.add(low, guard = Ui.button(this, "Jadikan HP ini penjaga", 1, v -> guard()), 10);
        Ui.add(low, note = Ui.text(this, "Sebagai penjaga, HP berbunyi dan mengirim foto ke Telegram saat ada gerakan. Layar ini harus tetap terbuka, sebaiknya sambil dicas.", 14, Ui.DIM, false), 10);
        Ui.add(low, Ui.button(this, "Kembali", 0, v -> finish()), 18);
        Ui.add(low, Ui.text(this, "Di layar ini tidak ada pengenalan orang, rekaman 24 jam, sirine rumah, dan gerak kamera. Semuanya dikerjakan laptop.", 13, Ui.DIM, false), 14);
        Ui.add(page, low, 0);
        ScrollView s = new ScrollView(this);
        s.setBackgroundColor(Ui.BG);
        s.addView(page);
        setContentView(s);
        fit();
        Net.told(this, "aplikasi", "kamera tanpa laptop", "layar dibuka");
    }

    private void half(LinearLayout row, View v) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, -2, 1);
        if (row.getChildCount() > 0) p.leftMargin = Ui.dp(this, 10);
        row.addView(v, p);
    }

    /** Gambar 16:9 selebar layar, atau setinggi layar saat HP dimiringkan. */
    private void fit() {
        int w = getResources().getDisplayMetrics().widthPixels, h = getResources().getDisplayMetrics().heightPixels;
        int high = Math.min(w * 9 / 16, h);
        stage.setLayoutParams(new LinearLayout.LayoutParams(-1, high));
        screen.setLayoutParams(new FrameLayout.LayoutParams(Math.min(w, high * 16 / 9), high, Gravity.CENTER));
    }

    @Override
    public void onConfigurationChanged(Configuration c) { super.onConfigurationChanged(c); fit(); }

    // ---------------------------------------------------------------- pemutar
    @Override
    protected void onStart() { super.onStart(); here = true; frame = SystemClock.elapsedRealtime(); ui.postDelayed(pulse, 5000); look(); }

    @Override
    protected void onStop() {
        here = false;
        ui.removeCallbacks(pulse);
        if (guarding) guard();
        close();
        super.onStop();
    }

    private void look() {
        if (searching || !here) return;
        searching = true;
        say("Mencari kamera di Wi-Fi...");
        Net.BACK.execute(() -> {
            StringBuilder why = new StringBuilder();
            Darurat.Cam k = Darurat.find(this, why);
            ui.post(() -> {
                searching = false;
                if (!here || isFinishing()) return;
                if (k == null) { say(why.toString()); ui.postDelayed(this::look, 15000); return; }
                cam = k;
                play();
            });
        });
    }

    private void play() {
        if (cam == null || player != null || !here || !screen.isAvailable()) return;
        try {
            lib = new LibVLC(this, new ArrayList<>(Arrays.asList("--no-stats", "--avcodec-fast", "--clock-jitter=0")));
            player = new MediaPlayer(lib);
            player.getVLCVout().setVideoSurface(screen.getSurfaceTexture());
            player.getVLCVout().setWindowSize(Math.max(1, screen.getWidth()), Math.max(1, screen.getHeight()));
            player.getVLCVout().attachViews();
            player.setEventListener(e -> {
                if (e.type == MediaPlayer.Event.Vout && e.getVoutCount() > 0) say("Langsung dari kamera");
                if (e.type == MediaPlayer.Event.EncounteredError || e.type == MediaPlayer.Event.EndReached) ui.post(() -> { close(); say("Kamera terputus, mencoba lagi..."); ui.postDelayed(this::look, 3000); });
            });
            Media m = new Media(lib, Uri.parse(cam.url()));
            m.setHWDecoderEnabled(true, false);
            for (String o : new String[]{":rtsp-tcp", ":network-caching=400", ":live-caching=300", ":rtsp-user=" + cam.user, ":rtsp-pwd=" + cam.password}) m.addOption(o);
            player.setMedia(m);
            m.release();
            player.setVolume(loud ? 100 : 0);
            player.play();
            opened = SystemClock.elapsedRealtime();
            motion.reset();
            say("Membuka gambar...");
        } catch (RuntimeException | UnsatisfiedLinkError e) {
            Log.w("cctv", "pemutar", e);
            close();
            say("Pemutar kamera tidak bisa jalan di HP ini");
            Net.told(this, "aplikasi", "kamera tanpa laptop", "pemutar gagal: " + e.getClass().getSimpleName());
        }
    }

    static boolean frozen(long now, long last) { return now - last > 15_000; }

    /** Sambungan kamera bisa membeku tanpa memberi tahu. Gambar yang tidak berganti berarti disambung ulang, dan penjaga mengabari bila kameranya hilang. */
    private final Runnable pulse = new Runnable() {
        @Override
        public void run() {
            if (!here) return;
            ui.postDelayed(this, 5000);
            long now = SystemClock.elapsedRealtime();
            if (player != null && frozen(now, Math.max(frame, opened))) {
                close();
                say("Gambar kamera berhenti, menyambung lagi...");
                look();
            }
            if (!frozen(now, frame)) {
                if (reported && guarding) tell("✅ Kamera terlihat lagi oleh HP penjaga (" + Net.phone() + ").");
                reported = false;
            } else if (guarding && !reported && now - Math.max(frame, guardedAt) > 60_000) {
                reported = true;
                ring();
                note.setText("Kamera tidak terlihat. HP ini belum bisa menjaga.");
                tell("⚠️ Kamera tidak terlihat oleh HP penjaga (" + Net.phone() + ") lebih dari satu menit. Mungkin listrik, Wi-Fi, atau kameranya mati. Saya terus mencoba.");
            }
        }
    };
    private long opened, guardedAt;

    private void tell(String text) {
        Net.BACK.execute(() -> { if (!Darurat.telegram(this, text, null)) Net.told(this, "alarm", "kamera HP penjaga", text); });
    }

    private void close() {
        if (taping) endTape();
        if (player != null) {
            player.setEventListener(null);
            player.stop();
            player.getVLCVout().detachViews();
            player.release();
            player = null;
        }
        if (lib != null) { lib.release(); lib = null; }
        if (bell != null) bell.stop();
    }

    private void say(String s) { ui.post(() -> state.setText(s)); }

    @Override
    public void onSurfaceTextureAvailable(android.graphics.SurfaceTexture t, int w, int h) { play(); }

    @Override
    public void onSurfaceTextureSizeChanged(android.graphics.SurfaceTexture t, int w, int h) { if (player != null) player.getVLCVout().setWindowSize(w, h); }

    @Override
    public boolean onSurfaceTextureDestroyed(android.graphics.SurfaceTexture t) { close(); return true; }

    @Override
    public void onSurfaceTextureUpdated(android.graphics.SurfaceTexture t) { frame = SystemClock.elapsedRealtime(); }

    // ---------------------------------------------------------------- tombol
    private void mute() {
        loud = !loud;
        if (player != null) player.setVolume(loud ? 100 : 0);
        sound.setText(loud ? "Matikan suara" : "Nyalakan suara");
    }

    private byte[] jpeg() {
        Bitmap b = player == null ? null : screen.getBitmap();
        if (b == null) return null;
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        b.compress(Bitmap.CompressFormat.JPEG, 88, o);
        return o.toByteArray();
    }

    private static String stamp() { return new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT).format(new Date()); }

    private void photo() {
        byte[] raw = jpeg();
        if (raw == null) { Toast.makeText(this, "Gambarnya belum muncul", Toast.LENGTH_SHORT).show(); return; }
        String n = "cctv-" + stamp() + ".jpg";
        Net.BACK.execute(() -> {
            String got = "tersimpan di folder Download";
            try { Main.keep(this, new ByteArrayInputStream(raw), n, "image/jpeg"); } catch (IOException e) { got = "gagal: " + e.getMessage(); }
            String s = got;
            Net.told(this, "simpan", n, s);
            ui.post(() -> Toast.makeText(this, "Foto " + s, Toast.LENGTH_LONG).show());
        });
    }

    private File tapes() { File d = new File(getCacheDir(), "rekam"); d.mkdirs(); return d; }

    private void tape() {
        if (player == null) { Toast.makeText(this, "Gambarnya belum muncul", Toast.LENGTH_SHORT).show(); return; }
        if (taping) { endTape(); return; }
        if (!player.record(tapes().getPath())) { Toast.makeText(this, "Rekaman belum bisa dimulai", Toast.LENGTH_SHORT).show(); return; }
        taping = true;
        tape.setText("Berhenti merekam");
        Net.told(this, "aplikasi", "rekam ke HP", "dimulai");
    }

    private void endTape() {
        taping = false;
        if (player != null) player.record(null);
        tape.setText("Rekam ke HP");
        Net.BACK.execute(() -> {
            try { Thread.sleep(1500); } catch (InterruptedException ignored) { }      // VLC menutup filenya dulu
            File[] all = tapes().listFiles();
            for (File f : all == null ? new File[0] : all) {
                if (f.length() == 0) { f.delete(); continue; }
                String ext = f.getName().substring(f.getName().lastIndexOf('.') + 1), n = "cctv-" + stamp() + "." + ext, got = "tersimpan di folder Download";
                try (InputStream in = Files.newInputStream(f.toPath())) { Main.keep(this, in, n, ext.equals("ts") ? "video/mp2t" : "video/" + ext); f.delete(); } catch (IOException e) { got = "gagal: " + e.getMessage(); }
                String s = got;
                Net.told(this, "simpan", n, s);
                ui.post(() -> Toast.makeText(this, "Rekaman " + s, Toast.LENGTH_LONG).show());
            }
        });
    }

    // ---------------------------------------------------------------- HP sebagai penjaga
    private void guard() {
        guarding = !guarding;
        guardedAt = SystemClock.elapsedRealtime();
        reported = false;
        motion.reset();
        guard.setText(guarding ? "Berhenti menjaga" : "Jadikan HP ini penjaga");
        Net.told(this, "aplikasi", "HP sebagai penjaga", guarding ? "dinyalakan" : "dimatikan");
        ui.removeCallbacks(watch);
        if (guarding) ui.postDelayed(watch, 3000); else if (bell != null) bell.stop();
    }

    private final Runnable watch = new Runnable() {
        @Override
        public void run() {
            if (!guarding || !here) return;
            ui.postDelayed(this, 600);
            Bitmap b = player == null ? null : screen.getBitmap(Gerak.W, Gerak.H);
            if (b == null) return;
            int[] px = new int[Gerak.W * Gerak.H];
            b.getPixels(px, 0, Gerak.W, 0, 0, Gerak.W, Gerak.H);
            b.recycle();
            if (motion.moved(px) && System.currentTimeMillis() - alarmed > 45_000) alarm();
        }
    };

    private void alarm() {
        alarmed = System.currentTimeMillis();
        String at = new SimpleDateFormat("HH.mm.ss", Locale.ROOT).format(new Date());
        note.setText("Gerakan terlihat pukul " + at);
        ring();
        byte[] raw = jpeg();
        Net.BACK.execute(() -> {
            boolean sent = raw != null && Darurat.telegram(this, "🚨 Gerakan di kamera pukul " + at + "\nDikirim langsung dari HP penjaga (" + Net.phone() + "), karena laptop CCTV tidak dipakai.", raw);
            if (!sent) Net.told(this, "alarm", "gerakan terlihat HP penjaga", "HP berbunyi, foto belum terkirim ke Telegram");
        });
    }

    private void ring() {
        if (bell == null) {
            bell = RingtoneManager.getRingtone(this, RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM));
            if (bell != null) bell.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).build());
        }
        if (bell != null) { bell.play(); ui.postDelayed(() -> { if (bell != null) bell.stop(); }, 8000); }
    }
}
