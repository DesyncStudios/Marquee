package app.marquee;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.Switch;

/** The on/off switch: cyan track when on (selection), graphite when off. */
final class Toggle extends View {
    interface OnChange {
        void changed(boolean on);
    }

    private boolean on;
    private float pos;
    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF r = new RectF();
    private OnChange listener;
    private final String label;

    Toggle(Context c, boolean on, String label) {
        super(c);
        this.on = on;
        this.pos = on ? 1f : 0f;
        this.label = label;
        setContentDescription(label);
        setClickable(true);
        setFocusable(true);
        setOnClickListener(v -> {
            set(!this.on, true);
            if (listener != null) {
                listener.changed(this.on);
            }
        });
        setMinimumWidth(K.dp(52));
        setMinimumHeight(K.dp(44));
    }

    void setOnChange(OnChange l) {
        this.listener = l;
    }

    boolean isOn() {
        return on;
    }

    void set(boolean value, boolean animate) {
        on = value;
        if (animate && K.motion()) {
            ValueAnimator a = ValueAnimator.ofFloat(pos, on ? 1f : 0f);
            a.setDuration(180);
            a.addUpdateListener(an -> {
                pos = (float) an.getAnimatedValue();
                invalidate();
            });
            a.start();
        } else {
            pos = on ? 1f : 0f;
            invalidate();
        }
        sendAccessibilityEvent(android.view.accessibility.AccessibilityEvent.TYPE_VIEW_CLICKED);
    }

    @Override
    protected void onMeasure(int w, int h) {
        setMeasuredDimension(K.dp(52), K.dp(44));
    }

    @Override
    public void onInitializeAccessibilityNodeInfo(AccessibilityNodeInfo info) {
        super.onInitializeAccessibilityNodeInfo(info);
        info.setClassName(Switch.class.getName());
        info.setCheckable(true);
        info.setChecked(on);
        info.setText(label);
    }

    @Override
    protected void onDraw(Canvas c) {
        float tw = K.dp(44), th = K.dp(26);
        float x = (getWidth() - tw) / 2, y = (getHeight() - th) / 2;
        int track = blend(K.BAR, K.SIGNAL, pos);
        p.setColor(track);
        r.set(x, y, x + tw, y + th);
        c.drawRoundRect(r, th / 2, th / 2, p);
        float kr = K.dp(10);
        float kx = x + K.dp(3) + kr + (tw - K.dp(6) - 2 * kr) * pos;
        p.setColor(blend(K.SUBTLE, K.GROUND, pos));
        c.drawCircle(kx, y + th / 2, kr, p);
    }

    private static int blend(int a, int b, float t) {
        int ar = (a >> 16) & 255, ag = (a >> 8) & 255, ab = a & 255;
        int br = (b >> 16) & 255, bg = (b >> 8) & 255, bb = b & 255;
        return 0xFF000000 | (Math.round(ar + (br - ar) * t) << 16) | (Math.round(ag + (bg - ag) * t) << 8) | Math.round(ab + (bb - ab) * t);
    }
}
