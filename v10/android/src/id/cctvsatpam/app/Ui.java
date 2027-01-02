package id.cctvsatpam.app;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Bentuk dasar layar, warnanya sama dengan aplikasi webnya. */
final class Ui {
    static final int BG = 0xFF0A3FC4, CARD = 0xFF0F2A63, INK = 0xFFFFFFFF, DIM = 0xFFBFD3FF, LINE = 0xFF2C55B0, BRAND = 0xFF5AA2FF, ON = 0xFF04143A, BAD = 0xFFFF8B86;

    private Ui() { }

    static int dp(Context c, float n) { return Math.round(n * c.getResources().getDisplayMetrics().density); }

    static LinearLayout col(Context c, int pad) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.VERTICAL);
        int p = dp(c, pad);
        l.setPadding(p, p, p, p);
        return l;
    }

    static TextView text(Context c, String s, float size, int color, boolean bold) {
        TextView t = new TextView(c);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(color);
        t.setLineSpacing(0, 1.15f);
        if (bold) t.setTypeface(t.getTypeface(), android.graphics.Typeface.BOLD);
        return t;
    }

    static GradientDrawable shape(Context c, int fill, int line) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(fill);
        g.setCornerRadius(dp(c, 18));
        if (line != 0) g.setStroke(dp(c, 1), line);
        return g;
    }

    /** kind: 0 biasa, 1 utama, 2 bahaya. */
    static Button button(Context c, String s, int kind, View.OnClickListener go) {
        Button b = new Button(c);
        b.setText(s);
        b.setAllCaps(false);
        b.setTextSize(16);
        b.setTextColor(kind == 1 ? ON : kind == 2 ? 0xFF2B0705 : INK);
        b.setBackground(new RippleDrawable(ColorStateList.valueOf(0x33FFFFFF), shape(c, kind == 1 ? BRAND : kind == 2 ? BAD : CARD, kind == 0 ? LINE : 0), null));
        b.setMinHeight(dp(c, 50));
        b.setStateListAnimator(null);
        b.setOnClickListener(go);
        return b;
    }

    static EditText input(Context c, String hint) {
        EditText e = new EditText(c);
        e.setHint(hint);
        e.setHintTextColor(DIM);
        e.setTextColor(INK);
        e.setTextSize(16);
        e.setBackground(shape(c, CARD, LINE));
        int p = dp(c, 13);
        e.setPadding(p, p, p, p);
        return e;
    }

    static void add(LinearLayout l, View v, int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(l.getContext(), top);
        if (v instanceof TextView && !(v instanceof Button) && !(v instanceof EditText)) ((TextView) v).setGravity(Gravity.START);
        l.addView(v, p);
    }
}
