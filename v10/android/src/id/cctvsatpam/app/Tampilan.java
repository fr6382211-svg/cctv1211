package id.cctvsatpam.app;

import android.content.Context;
import android.util.Log;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;

/** Tampilan ikut di dalam aplikasi. Bila laptop sudah memakai versi lebih baru, tampilannya disalin supaya aplikasi tidak perlu dipasang ulang tiap perubahan kecil. */
final class Tampilan {
    private Tampilan() { }

    private static File dir(Context c) { return new File(c.getNoBackupFilesDir(), "tampilan"); }

    private static String have(Context c) {
        String v = Net.prefs(c).getString("tampilan", "");
        return newer(v, BuildInfo.UI) && Net.prefs(c).getInt("tampilan_app", 0) == BuildInfo.CODE ? v : BuildInfo.UI;
    }

    static boolean newer(String a, String b) {
        String[] x = a.split("\\."), y = b.split("\\.");
        try {
            for (int i = 0; i < Math.max(x.length, y.length); i++) {
                int p = i < x.length ? Integer.parseInt(x[i]) : 0, q = i < y.length ? Integer.parseInt(y[i]) : 0;
                if (p != q) return p > q;
            }
        } catch (NumberFormatException ignored) { }
        return false;
    }

    static byte[] read(Context c, String name) throws IOException {
        File f = new File(dir(c), name);
        if (!have(c).equals(BuildInfo.UI) && f.isFile()) return Files.readAllBytes(f.toPath());
        try (InputStream in = c.getAssets().open("ui/" + name)) { return Net.read(in); } catch (java.io.FileNotFoundException e) { return null; }
    }

    /** Hanya dari laptop yang sudah terbukti. Semua file dicocokkan dulu, baru dipakai bersama-sama saat aplikasi dibuka lagi. */
    static void update(Context c) {
        try {
            JSONObject d = Net.call(c, "/api/app/ui", "GET", null, 15000).json(), files = d.optJSONObject("files");
            String v = d.optString("version");
            if (files == null || !files.has("index.html") || !files.has("app.js") || d.optInt("app", 99) > BuildInfo.CODE || !newer(v, have(c))) return;
            File t = new File(c.getNoBackupFilesDir(), "tampilan.baru");
            wipe(t);
            t.mkdirs();
            List<String> names = new ArrayList<>();
            for (Iterator<String> i = files.keys(); i.hasNext(); ) names.add(i.next());
            for (String n : names) {
                Net.Answer a = n.matches("[\\w.-]+") ? Net.call(c, "/" + n, "GET", null, 30000) : new Net.Answer();
                if (!a.ok() || !Net.hex(Net.shaOf(a.raw)).equals(files.optString(n))) { wipe(t); return; }
                Files.write(new File(t, n).toPath(), a.raw);
            }
            Net.prefs(c).edit().remove("tampilan").commit();
            wipe(dir(c));
            if (t.renameTo(dir(c))) Net.prefs(c).edit().putString("tampilan", v).putInt("tampilan_app", BuildInfo.CODE).commit();
        } catch (IOException | RuntimeException e) {
            Log.w("cctv", "tampilan baru", e);
        }
    }

    private static void wipe(File d) {
        File[] all = d.listFiles();
        for (File f : all == null ? new File[0] : all) f.delete();
        d.delete();
    }
}
