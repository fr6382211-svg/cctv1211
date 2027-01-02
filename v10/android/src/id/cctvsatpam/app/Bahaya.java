package id.cctvsatpam.app;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Intent;
import android.graphics.Bitmap;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.ImageView;
import android.widget.LinearLayout;

/** Layar penuh saat ada bahaya, muncul juga di atas layar kunci. */
public class Bahaya extends Activity {
    static volatile Bitmap picture;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (Build.VERSION.SDK_INT < 27) getWindow().addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON);
        draw(getIntent());
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        setIntent(i);
        draw(i);
    }

    private void draw(Intent i) {
        LinearLayout l = Ui.col(this, 22);
        l.setGravity(Gravity.CENTER);
        l.setBackgroundColor(0xFF2A1216);
        Ui.add(l, Ui.text(this, i.getStringExtra("title"), 28, 0xFFFFFFFF, true), 0);
        Ui.add(l, Ui.text(this, i.getStringExtra("text"), 17, 0xFFF3C9C7, false), 6);
        if (picture != null) {
            ImageView v = new ImageView(this);
            v.setImageBitmap(picture);
            v.setAdjustViewBounds(true);
            Ui.add(l, v, 18);
        }
        Ui.add(l, Ui.button(this, "Buka CCTV", 1, v -> {
            Net.told(this, "alarm", "buka CCTV", "dibuka dari layar bahaya");
            unlocked(() -> startActivity(new Intent(this, Main.class).setAction("lihat").putExtra("eid", i.getStringExtra("eid"))));
        }), 22);
        if (i.getBooleanExtra("siren", false)) Ui.add(l, Ui.button(this, "Matikan sirine", 2, v -> unlocked(() -> Jaga.sirenOff(this))), 10);
        Ui.add(l, Ui.button(this, "Senyapkan HP ini", 0, v -> {
            Net.told(this, "senyap", "dari layar bahaya", "HP disenyapkan");
            Jaga.hush(this);
            finish();
        }), 10);
        setContentView(l);
        l.setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
    }

    private void unlocked(Runnable go) {
        Jaga.hush(this);
        KeyguardManager k = getSystemService(KeyguardManager.class);
        if (!k.isKeyguardLocked()) { go.run(); finish(); return; }
        k.requestDismissKeyguard(this, new KeyguardManager.KeyguardDismissCallback() {
            @Override
            public void onDismissSucceeded() { go.run(); finish(); }
        });
    }
}
