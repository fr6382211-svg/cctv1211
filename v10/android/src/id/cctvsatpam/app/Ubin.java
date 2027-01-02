package id.cctvsatpam.app;

import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;
import android.widget.Toast;

import org.json.JSONException;
import org.json.JSONObject;

/** Tombol Siaga di panel cepat Android. HP yang terkunci harus dibuka dulu. */
public class Ubin extends TileService {
    @Override
    public void onStartListening() {
        show(Net.prefs(this).getString("mode", ""));
        Net.BACK.execute(() -> {
            JSONObject d = Net.call(this, "/api/app/feed", "GET", null, 8000).json();
            if (d.has("mode")) Net.prefs(this).edit().putString("mode", d.optString("mode")).apply();
            getMainExecutorCompat().execute(() -> show(d.optString("mode", "")));
        });
    }

    private java.util.concurrent.Executor getMainExecutorCompat() { return r -> new android.os.Handler(getMainLooper()).post(r); }

    private void show(String mode) {
        Tile t = getQsTile();
        if (t == null) return;
        t.setLabel(mode.equals("privasi") ? "CCTV privasi" : mode.equals("siaga") ? "CCTV siaga" : "Siaga CCTV");
        t.setState(mode.isEmpty() ? Tile.STATE_UNAVAILABLE : mode.equals("siaga") ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
        t.updateTile();
    }

    @Override
    public void onClick() {
        unlockAndRun(() -> {
            String to = Net.prefs(this).getString("mode", "").equals("siaga") ? "normal" : "siaga";
            Net.BACK.execute(() -> {
                Net.Answer a;
                try { a = Net.call(this, "/api/mode", "POST", new JSONObject().put("mode", to), 10000); } catch (JSONException e) { return; }
                if (a.ok()) Net.prefs(this).edit().putString("mode", to).apply();
                if (a.code == 0) Net.told(this, "ubin", "mode " + to, "gagal: laptop tidak terjangkau");
                getMainExecutorCompat().execute(() -> {
                    if (a.ok()) show(to);
                    Toast.makeText(this, a.ok() ? "Mode CCTV: " + to : a.text(), Toast.LENGTH_LONG).show();
                });
            });
        });
    }
}
