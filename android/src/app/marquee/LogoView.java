package app.marquee;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;

/**
 * Pulse, the logo: graphite tile, white bars, cyan centre bar. Its colours
 * never change; while something plays, the bars move gently.
 */
final class LogoView extends View {
    // the seven-bar drawing, on a 64 grid: x, y, height (all bars 5 wide)
    private static final float[][] BARS = {{10.6f, 15f, 34f}, {16.9f, 23.3f, 25.7f}, {23.2f, 31.6f, 17.4f},
            {29.5f, 40f, 9f}, {35.8f, 31.6f, 17.4f}, {42.1f, 23.3f, 25.7f}, {48.4f, 15f, 34f}};
    private final Paint tile = new Paint(Paint.ANTI_ALIAS_FLAG), bar = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF r = new RectF();
    private boolean playing = false;
    private float phase = 0f;
    private ValueAnimator anim;
    private final float corner;

    LogoView(Context c, float cornerOn64) {
        super(c);
        this.corner = cornerOn64;
        tile.setColor(K.TILE);
        setContentDescription("Marquee");
    }

    void setPlaying(boolean on) {
        if (on == playing) {
            return;
        }
        playing = on;
        if (anim != null) {
            anim.cancel();
            anim = null;
        }
        if (on && K.motion()) {
            anim = ValueAnimator.ofFloat(0f, (float) (Math.PI * 2));
            anim.setDuration(1600);
            anim.setRepeatCount(ValueAnimator.INFINITE);
            anim.setInterpolator(new android.view.animation.LinearInterpolator());
            anim.addUpdateListener(a -> {
                phase = (float) a.getAnimatedValue();
                invalidate();
            });
            if (isAttachedToWindow()) {
                anim.start();
            }
        } else {
            phase = 0f;
            invalidate();
        }
    }

    @Override
    protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        if (anim != null && !anim.isStarted()) {
            anim.start();
        }
    }

    @Override
    protected void onDetachedFromWindow() {
        super.onDetachedFromWindow();
        if (anim != null) {
            anim.cancel();
        }
    }

    @Override
    protected void onDraw(Canvas c) {
        float s = Math.min(getWidth(), getHeight()) / 64f;
        float rad = corner * s;
        r.set(0, 0, 64 * s, 64 * s);
        c.drawRoundRect(r, rad, rad, tile);
        for (int i = 0; i < BARS.length; i++) {
            float[] b = BARS[i];
            float bottom = (b[1] + b[2]) * s;
            float h = b[2] * s;
            if (i != 3 && playing) {
                int d = Math.abs(i - 3);
                float k = 0.84f + 0.16f * (float) Math.cos(phase + d * 0.9f);
                h *= k;
            }
            bar.setColor(i == 3 ? K.SIGNAL : K.INK);
            r.set(b[0] * s, bottom - h, (b[0] + 5f) * s, bottom);
            c.drawRoundRect(r, 2.5f * s, 2.5f * s, bar);
        }
    }
}
