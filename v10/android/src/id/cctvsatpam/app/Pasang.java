package id.cctvsatpam.app;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInstaller;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.widget.Toast;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;

/** Pembaruan aplikasi dari laptop CCTV. Android sendiri menolak file yang tidak ditandatangani pembuat yang sama. */
public class Pasang extends BroadcastReceiver {
    static void start(Activity a) {
        if (!a.getPackageManager().canRequestPackageInstalls()) {
            Toast.makeText(a, "Izinkan CCTV Satpam memasang pembaruan, lalu tekan Pasang lagi", Toast.LENGTH_LONG).show();
            a.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + a.getPackageName())));
            return;
        }
        Toast.makeText(a, "Mengunduh pembaruan dari laptop...", Toast.LENGTH_SHORT).show();
        Net.BACK.execute(() -> {
            String why = install(a);
            if (!why.isEmpty()) a.runOnUiThread(() -> Toast.makeText(a, why, Toast.LENGTH_LONG).show());
        });
    }

    /** Dialirkan langsung ke pemasang Android, karena filenya puluhan MB. */
    private static String install(Context c) {
        String b = Net.ready(c);
        if (b.isEmpty()) return "Laptop CCTV tidak terjangkau";
        PackageInstaller pi = c.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams p = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        p.setAppPackageName(c.getPackageName());
        HttpURLConnection h = null;
        int id = -1;
        try {
            h = Net.open(c, b + "/aplikasi.apk", "GET", 180000);
            if (h.getResponseCode() != 200) return "Laptop belum punya file pembaruannya. Coba lagi beberapa menit lagi.";
            id = pi.createSession(p);
            try (PackageInstaller.Session s = pi.openSession(id); InputStream in = h.getInputStream()) {
                try (OutputStream o = s.openWrite("app", 0, -1)) {
                    Simpanan.pour(in, o);
                    s.fsync(o);
                }
                int flag = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
                s.commit(PendingIntent.getBroadcast(c, 9, new Intent(c, Pasang.class), flag).getIntentSender());
                id = -1;
                return "";
            }
        } catch (IOException | RuntimeException e) {
            if (id >= 0) try { pi.abandonSession(id); } catch (RuntimeException ignored) { }      // kalau tidak, 43 MB tertinggal di HP tiap kali gagal
            return "Pembaruan gagal: " + e.getMessage();
        } finally {
            if (h != null) h.disconnect();
        }
    }

    @Override
    public void onReceive(Context c, Intent i) {
        int st = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        if (st == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent ask = i.getParcelableExtra(Intent.EXTRA_INTENT);
            if (ask != null) c.startActivity(ask.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } else if (st != PackageInstaller.STATUS_SUCCESS && st != PackageInstaller.STATUS_FAILURE_ABORTED) {
            Toast.makeText(c, "Pembaruan gagal: " + i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE), Toast.LENGTH_LONG).show();
        }
    }
}
