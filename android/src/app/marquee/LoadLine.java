package app.marquee;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.View;

/** The thin cyan line at the top while something loads; the last data stays visible underneath. */
final class LoadLine extends View {
    private final Paint p = new Paint();
    private float t = 0f;
    private ValueAnimator anim;
    private boolean on = false;

    LoadLine(Context c) {
        super(c);
        p.setColor(K.SIGNAL);
        setVisibility(INVISIBLE);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }

    void show(boolean show) {
        if (show == on) {
            return;
        }
        on = show;
        if (show) {
            setAlpha(1f);
            setVisibility(VISIBLE);
            if (anim == null && K.motion()) {
                anim = ValueAnimator.ofFloat(0f, 1f);
                anim.setDuration(1100);
                anim.setRepeatCount(ValueAnimator.INFINITE);
                anim.addUpdateListener(a -> {
                    t = (float) a.getAnimatedValue();
                    invalidate();
                });
                anim.start();
            }
        } else {
            animate().alpha(0f).setDuration(200).withEndAction(() -> {
                if (!on) {
                    setVisibility(INVISIBLE);
                    if (anim != null) {
                        anim.cancel();
                        anim = null;
                    }
                }
            }).start();
        }
    }

    @Override
    protected void onDraw(Canvas c) {
        float w = getWidth();
        if (anim == null) {
            c.drawRect(0, 0, w, getHeight(), p);
            return;
        }
        float seg = w * 0.38f;
        float x = -seg + (w + seg) * t;
        c.drawRect(x, 0, x + seg, getHeight(), p);
    }
}
