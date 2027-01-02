package id.cctvsatpam.app;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** HP baru menyala atau aplikasi baru diperbarui: penjaga alarm dinyalakan lagi. */
public class Mulai extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        String a = i.getAction();
        if (Intent.ACTION_BOOT_COMPLETED.equals(a) || Intent.ACTION_MY_PACKAGE_REPLACED.equals(a)) Jaga.start(c);
    }
}
