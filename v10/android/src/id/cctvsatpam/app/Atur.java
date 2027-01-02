package id.cctvsatpam.app;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.KeyguardManager;
import android.app.NotificationManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.provider.Settings;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.Toast;

/** Pengaturan yang hanya berlaku di HP ini. Pengaturan CCTV-nya sendiri ada di halaman Atur. */
public class Atur extends Activity {
    @Override
    protected void onResume() {
        super.onResume();
        draw();
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] what, int[] got) {
        Net.told(this, "aplikasi", "izin notifikasi", got.length > 0 && got[0] == PackageManager.PERMISSION_GRANTED ? "diizinkan" : "ditolak");
        if (got.length > 0 && got[0] != PackageManager.PERMISSION_GRANTED) startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
    }

    private void draw() {
        SharedPreferences p = Net.prefs(this);
        LinearLayout l = Ui.col(this, 20);
        Ui.add(l, Ui.text(this, "Aplikasi di HP ini", 25, Ui.INK, true), 0);
        Ui.add(l, Ui.text(this, Net.base.isEmpty() ? "Belum tersambung ke laptop CCTV" : "Tersambung lewat " + (Net.base.startsWith("https") ? "link luar rumah" : "Wi-Fi rumah") + "\n" + Net.base, 14, Ui.DIM, false), 4);

        flip(l, "Kunci dengan sidik jari atau PIN HP", "Diminta tiap kali aplikasi dibuka lagi setelah satu menit.", p.getBoolean("kunci", false), on -> {
            if (on && !getSystemService(KeyguardManager.class).isDeviceSecure()) {
                Toast.makeText(this, "Pasang dulu PIN atau sidik jari di pengaturan HP", Toast.LENGTH_LONG).show();
                return false;
            }
            p.edit().putBoolean("kunci", on).apply();
            Net.told(this, "aplikasi", "kunci sidik jari", on ? "dinyalakan" : "dimatikan");
            return true;
        });
        flip(l, "Alarm bahaya di HP", "HP berbunyi dan layarnya menyala saat ada bahaya, walau aplikasinya ditutup.", p.getBoolean("alarm", true), on -> {
            p.edit().putBoolean("alarm", on).apply();
            Net.told(this, "aplikasi", "alarm bahaya di HP", on ? "dinyalakan" : "dimatikan");
            if (on) Jaga.start(this); else Jaga.stop(this);
            return true;
        });
        flip(l, "Hanya kejadian bahaya", "Kejadian waspada tidak memunculkan pemberitahuan di HP ini. Telegram tetap menerimanya.", p.getBoolean("hanya_bahaya", false), on -> {
            p.edit().putBoolean("hanya_bahaya", on).apply();
            Net.told(this, "aplikasi", "hanya kejadian bahaya", on ? "dinyalakan" : "dimatikan");
            return true;
        });

        NotificationManager nm = getSystemService(NotificationManager.class);
        if (!nm.areNotificationsEnabled()) need(l, "Pemberitahuan belum diizinkan, jadi alarm tidak akan berbunyi.", "Izinkan pemberitahuan", () -> {
            if (Build.VERSION.SDK_INT >= 33) requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
            else startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
        });
        if (!getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName())) need(l, "Penghemat baterai bisa menghentikan alarm saat HP lama tidak dipakai.", "Izinkan berjalan terus", () ->
                startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName()))));
        if (Build.VERSION.SDK_INT >= 34 && !nm.canUseFullScreenIntent()) need(l, "Layar bahaya belum boleh muncul di atas layar kunci.", "Izinkan layar penuh", () ->
                startActivity(new Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:" + getPackageName()))));

        Ui.add(l, Ui.button(this, "Cari ulang laptop CCTV", 0, v -> {
            Net.told(this, "aplikasi", "cari ulang laptop CCTV", "");
            startActivity(new Intent(this, Main.class).setAction("cari"));
            finish();
        }), 26);
        Ui.add(l, Ui.button(this, "Periksa pembaruan aplikasi", 0, v -> Net.BACK.execute(() -> {
            Net.Answer a = Net.call(this, "/api/app/info", "GET", null, 10000);
            org.json.JSONObject apk = a.json().optJSONObject("apk");
            boolean fresh = apk != null && apk.optInt("code") > BuildInfo.CODE;
            Net.told(this, "aplikasi", "periksa pembaruan aplikasi", !a.ok() ? "gagal: " + a.text() : fresh ? "ada versi " + apk.optString("name") : "sudah terbaru");
            runOnUiThread(() -> {
                if (isFinishing()) return;
                if (fresh) new AlertDialog.Builder(this).setMessage("Ada versi " + apk.optString("name") + ". Pasang sekarang?").setPositiveButton("Pasang", (d, w) -> Pasang.start(this)).setNegativeButton("Nanti", null).show();
                else Toast.makeText(this, a.ok() ? "Aplikasi sudah versi terbaru" : a.text(), Toast.LENGTH_LONG).show();
            });
        })), 10);
        Ui.add(l, Ui.button(this, "Kembali", 0, v -> finish()), 10);
        Ui.add(l, Ui.text(this, "Versi aplikasi " + Net.VERSION + "\nSemua yang dilakukan di aplikasi ini dilaporkan ke Telegram pemilik. Password dan kode tidak ikut dikirim.", 13, Ui.DIM, false), 22);
        ScrollView s = new ScrollView(this);
        s.setBackgroundColor(Ui.BG);
        s.addView(l);
        setContentView(s);
    }

    private interface Choice { boolean set(boolean on); }

    private void flip(LinearLayout l, String title, String help, boolean on, Choice go) {
        Switch s = new Switch(this);
        s.setText(title);
        s.setTextSize(17);
        s.setTextColor(Ui.INK);
        s.setMinHeight(Ui.dp(this, 48));
        s.setChecked(on);
        s.setOnCheckedChangeListener((v, now) -> {
            if (!go.set(now)) { s.setOnCheckedChangeListener(null); draw(); }
        });
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1, -2);
        p.topMargin = Ui.dp(this, 18);
        l.addView(s, p);
        Ui.add(l, Ui.text(this, help, 14, Ui.DIM, false), 0);
    }

    private void need(LinearLayout l, String why, String yes, Runnable go) {
        LinearLayout box = Ui.col(this, 14);
        box.setBackground(Ui.shape(this, 0xFF3A2B10, 0));
        Ui.add(box, Ui.text(this, why, 15, 0xFFF5B850, false), 0);
        Ui.add(box, Ui.button(this, yes, 0, v -> {
            Net.told(this, "aplikasi", yes.toLowerCase(java.util.Locale.ROOT), "halaman izin dibuka");
            try { go.run(); } catch (RuntimeException e) { Toast.makeText(this, "Buka lewat pengaturan HP", Toast.LENGTH_LONG).show(); }
        }), 10);
        Ui.add(l, box, 18);
    }
}
