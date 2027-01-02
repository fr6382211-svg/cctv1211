package id.cctvsatpam.app;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.view.View;
import android.widget.RemoteViews;

import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** Widget layar utama: gambar kamera terakhir, mode, dan tombol cepat. */
public class Layar extends AppWidgetProvider {
    private static volatile long last;

    @Override
    public void onUpdate(Context c, AppWidgetManager m, int[] ids) { work(c, goAsync()); }

    @Override
    public void onReceive(Context c, Intent i) {
        if ("segarkan".equals(i.getAction())) { Net.told(c, "aplikasi", "widget", "gambar disegarkan"); Net.retry(); work(c, goAsync()); } else super.onReceive(c, i);
    }

    private static void work(Context c, PendingResult done) {
        Net.BACK.execute(() -> { try { draw(c.getApplicationContext()); } finally { if (done != null) done.finish(); } });
    }

    private static int[] ids(Context c) { return AppWidgetManager.getInstance(c).getAppWidgetIds(new ComponentName(c, Layar.class)); }

    /** Dipanggil penjaga: saat ada kejadian, atau paling sering tiap 10 menit. */
    static void refresh(Context c, boolean now) {
        if (ids(c).length == 0 || (!now && System.currentTimeMillis() - last < 600_000)) return;
        work(c, null);
    }

    static void draw(Context c) {
        last = System.currentTimeMillis();
        SharedPreferences p = Net.prefs(c);
        boolean signed = !Net.token(c).isEmpty(), shut = p.getBoolean("kunci", false);
        RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget);
        Net.Answer a = signed ? Net.call(c, "/api/state", "GET", null, 8000) : new Net.Answer();
        JSONObject d = a.json();
        String mode = d.optString("mode", p.getString("mode", ""));
        boolean live = a.ok() && d.optJSONObject("camera") != null && d.optJSONObject("camera").optBoolean("online") && !mode.equals("privasi");
        v.setTextViewText(R.id.judul, !signed ? "Belum masuk" : !a.ok() ? "Laptop mati" : mode.equals("siaga") ? "Siaga" : mode.equals("privasi") ? "Privasi" : live ? "Kamera menyala" : "Kamera terputus");
        v.setTextViewText(R.id.jam, new SimpleDateFormat("HH.mm", Locale.ROOT).format(new Date()));
        Bitmap b = null;
        if (live && !shut) {      // dengan kunci aplikasi, gambar rumah tidak ditaruh di layar utama
            Net.Answer g = Net.call(c, "/api/live.jpg", "GET", null, 10000);
            if (g.ok()) {
                BitmapFactory.Options o = new BitmapFactory.Options();
                o.inJustDecodeBounds = true;
                BitmapFactory.decodeByteArray(g.raw, 0, g.raw.length, o);
                o.inSampleSize = Math.max(1, Integer.highestOneBit(Math.max(1, o.outWidth / 640)));
                o.inJustDecodeBounds = false;
                b = BitmapFactory.decodeByteArray(g.raw, 0, g.raw.length, o);
            }
        }
        v.setViewVisibility(R.id.gambar, b == null ? View.GONE : View.VISIBLE);
        if (b != null) v.setImageViewBitmap(R.id.gambar, b);
        int f = PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
        v.setOnClickPendingIntent(R.id.semua, PendingIntent.getActivity(c, 21, new Intent(c, Main.class).setAction("pantau"), f));
        v.setOnClickPendingIntent(R.id.segarkan, PendingIntent.getBroadcast(c, 22, new Intent(c, Layar.class).setAction("segarkan"), f));
        v.setOnClickPendingIntent(R.id.sirine, PendingIntent.getActivity(c, 23, new Intent(c, Main.class).setAction("sirine"), f));
        AppWidgetManager.getInstance(c).updateAppWidget(ids(c), v);
    }
}
