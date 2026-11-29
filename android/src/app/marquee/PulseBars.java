package app.marquee;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;

/**
 * The one data motif, taken from the logo: thin bars, newest on the right in
 * cyan, recent ones lighter, history graphite. Shifts left as samples arrive.
 */
final class PulseBars extends View {
    private float[] values = new float[0];
    private int count = 28;
    private float barW, gap;
    private int newest = K.SIGNAL, recent = K.BAR_RECENT, old = K.BAR;
    private int[] colors; // optional colour per bar (drive temperatures)
    private float shift = 0f;
    private ValueAnimator anim;
    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF r = new RectF();

    PulseBars(Context c, int count, float barWdp, float gapDp) {
        super(c);
        this.count = count;
        this.barW = K.dp(barWdp);
        this.gap = Math.max(1, K.dp(gapDp));
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }

    private boolean fit = false, left = false;

    /** Few bars (drives): start at the left edge. */
    PulseBars left() {
        left = true;
        return this;
    }

    /** Spread count bars across the whole width instead of a fixed bar width. */
    PulseBars fit() {
        fit = true;
        return this;
    }

    void colors(int newest, int recent, int old) {
        this.newest = newest;
        this.recent = recent;
        this.old = old;
        invalidate();
    }

    /** Values oldest first; the last count are drawn. animate: slide the new one in. */
    void set(float[] v, boolean animate) {
        this.values = v == null ? new float[0] : v.clone();
        this.colors = null;
        if (animate && K.motion() && isAttachedToWindow()) {
            if (anim != null) {
                anim.cancel();
            }
            anim = ValueAnimator.ofFloat(1f, 0f);
            anim.setDuration(420);
            anim.addUpdateListener(a -> {
                shift = (float) a.getAnimatedValue();
                invalidate();
            });
            anim.start();
        } else {
            shift = 0f;
            invalidate();
        }
    }

    void set(float[] v, int[] perBarColors) {
        this.values = v == null ? new float[0] : v.clone();
        this.colors = perBarColors;
        shift = 0f;
        invalidate();
    }

    @Override
    protected void onDraw(Canvas c) {
        float h = getHeight(), w = getWidth();
        int n = Math.min(count, values.length);
        if (n == 0) {
            return;
        }
        float max = 0;
        for (int i = values.length - n; i < values.length; i++) {
            max = Math.max(max, values[i]);
        }
        float bw = fit ? Math.max(1, (w - gap * (count - 1)) / count) : barW;
        float step = bw + gap;
        float x0 = left ? 0 : w - step * n + gap + shift * step;
        float rad = Math.min((fit ? Math.max(1, (w - gap * (count - 1)) / count) : barW) / 2, K.dp(1.2f));
        for (int k = 0; k < n; k++) {
            int i = values.length - n + k;
            float v = values[i];
            float bh = max <= 0 ? K.dp(2) : Math.max(K.dp(2), (v / max) * h);
            float x = x0 + k * step;
            if (x + bw < 0) {
                continue;
            }
            int col;
            if (colors != null && k < colors.length) {
                col = colors[k];
            } else if (k == n - 1) {
                col = newest;
            } else if (k >= n - 8) {
                col = recent;
            } else {
                col = old;
            }
            p.setColor(col);
            r.set(x, h - bh, x + bw, h);
            c.drawRoundRect(r, rad, rad, p);
        }
    }
}
