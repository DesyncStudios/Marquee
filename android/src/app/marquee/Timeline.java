package app.marquee;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.Shader;
import android.view.View;
import android.view.animation.LinearInterpolator;

/**
 * The play-head: a full-width line, cyan up to "now", with a head that glides
 * every second and breathes a soft glow. Paused heads turn grey and stop.
 */
final class Timeline extends View {
    private float progress = 0f, shown = 0f;
    private boolean paused = false;
    private float glow = 0.5f;
    private ValueAnimator glide, breathe;
    private final Paint line = new Paint(Paint.ANTI_ALIAS_FLAG), fill = new Paint(Paint.ANTI_ALIAS_FLAG),
            head = new Paint(Paint.ANTI_ALIAS_FLAG), halo = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float stroke;
    private final boolean showHead;

    Timeline(Context c, float strokeDp, boolean showHead) {
        super(c);
        this.stroke = K.dp(strokeDp);
        this.showHead = showHead;
        line.setColor(K.LINE);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }

    void trackColor(int c) {
        line.setColor(c);
        invalidate();
    }

    void set(float p, boolean paused) {
        p = Math.max(0, Math.min(1, p));
        boolean stateChanged = paused != this.paused;
        this.paused = paused;
        this.progress = p;
        if (stateChanged) {
            breathing();
        }
        if (!K.motion() || !isAttachedToWindow() || Math.abs(p - shown) > 0.05f) {
            if (glide != null) {
                glide.cancel();
            }
            shown = p;
            invalidate();
            return;
        }
        if (glide != null) {
            glide.cancel();
        }
        glide = ValueAnimator.ofFloat(shown, p);
        glide.setDuration(950);
        glide.setInterpolator(new LinearInterpolator());
        glide.addUpdateListener(a -> {
            shown = (float) a.getAnimatedValue();
            invalidate();
        });
        glide.start();
    }

    private void breathing() {
        if (breathe != null) {
            breathe.cancel();
            breathe = null;
        }
        if (paused || !showHead || !K.motion() || !isAttachedToWindow()) {
            glow = 0.5f;
            invalidate();
            return;
        }
        breathe = ValueAnimator.ofFloat(0.35f, 1f);
        breathe.setDuration(1100);
        breathe.setRepeatMode(ValueAnimator.REVERSE);
        breathe.setRepeatCount(ValueAnimator.INFINITE);
        breathe.addUpdateListener(a -> {
            glow = (float) a.getAnimatedValue();
            invalidate();
        });
        breathe.start();
    }

    @Override
    protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        breathing();
    }

    @Override
    protected void onDetachedFromWindow() {
        super.onDetachedFromWindow();
        if (breathe != null) {
            breathe.cancel();
            breathe = null;
        }
        if (glide != null) {
            glide.cancel();
        }
    }

    @Override
    protected void onDraw(Canvas c) {
        float w = getWidth(), h = getHeight(), cy = h / 2f;
        line.setStrokeWidth(stroke);
        c.drawRect(0, cy - stroke / 2, w, cy + stroke / 2, line);
        int col = paused ? K.SUBTLE : K.SIGNAL;
        fill.setColor(col);
        float x = shown * w;
        c.drawRect(0, cy - stroke / 2, x, cy + stroke / 2, fill);
        if (!showHead) {
            return;
        }
        float r = K.dp(5);
        float hx = Math.max(r, Math.min(w - r, x));
        if (!paused) {
            float gr = K.dp(9) + K.dp(5) * glow;
            int a = Math.round(90 + 90 * glow);
            halo.setShader(new RadialGradient(hx, cy, gr, new int[]{(a << 24) | 0x3FD0FF, 0x003FD0FF}, null, Shader.TileMode.CLAMP));
            c.drawCircle(hx, cy, gr, halo);
        }
        head.setColor(col);
        c.drawCircle(hx, cy, r, head);
    }
}
