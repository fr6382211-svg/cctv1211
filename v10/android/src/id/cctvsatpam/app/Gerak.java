package id.cctvsatpam.app;

/** Pendeteksi gerakan sederhana: gambar kecil dibandingkan dengan rata-rata beberapa detik terakhir. */
final class Gerak {
    static final int W = 96, H = 54;
    private float[] base;
    private int hits, warm;

    void reset() { base = null; hits = 0; warm = 0; }

    boolean moved(int[] px) {
        float[] g = new float[px.length];
        float sum = 0, old = 0;
        for (int i = 0; i < px.length; i++) { g[i] = ((px[i] >> 16 & 255) * 3 + (px[i] >> 8 & 255) * 6 + (px[i] & 255)) / 10f; sum += g[i]; }
        if (base == null) { base = g; return false; }
        for (float v : base) old += v;
        float shift = (sum - old) / px.length;      // terang berubah serempak (lampu, awan) bukan gerakan
        int n = 0;
        for (int i = 0; i < px.length; i++) {
            if (Math.abs(g[i] - base[i] - shift) > 22) n++;
            base[i] += (g[i] - base[i]) * 0.12f;
        }
        if (++warm < 5) return false;
        float part = n / (float) px.length;
        hits = part > 0.012f && part < 0.6f ? hits + 1 : 0;      // hampir seluruh gambar berubah: kamera berputar atau pindah ke mode malam
        return hits >= 2;
    }
}
