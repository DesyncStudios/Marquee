package app.marquee;

import android.animation.ValueAnimator;
import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.MotionEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.TextView;

/**
 * For actions that interrupt people (restart Jellyfin): press and hold until
 * the button fills. Letting go early does nothing and says so. With TalkBack,
 * a double-tap asks first instead.
 */
@SuppressLint("AppCompatCustomView")
final class HoldButton extends TextView {
    interface OnHeld {
        void held();
    }

    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF r = new RectF();
    private float progress = 0f;
    private ValueAnimator anim;
    private OnHeld onHeld;
    private Runnable onTooShort;
    private boolean done = false;

    HoldButton(Context c, String label) {
        super(c);
        setText(label);
        setTextSize(13);
        setTextColor(K.CRIT);
        setTypeface(K.MEDIUM);
        setGravity(Gravity.CENTER);
        setPadding(K.dp(14), 0, K.dp(14), 0);
        setMinHeight(K.dp(40));
        setBackground(K.outline(0x99FF6B7A, 8));
        fill.setColor(0x33FF6B7A);
        setClickable(true);
        setFocusable(true);
    }

    private Runnable askInstead;

    /** held: the press completed. tooShort: let go early. ask: keyboard / TalkBack activation (confirm first). */
    void setOnHeld(OnHeld h, Runnable tooShort, Runnable ask) {
        this.onHeld = h;
        this.onTooShort = tooShort;
        this.askInstead = ask;
    }

    @SuppressLint("ClickableViewAccessibility")
    @Override
    public boolean onTouchEvent(MotionEvent e) {
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                done = false;
                start();
                return true;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                if (!done) {
                    cancelHold();
                    if (e.getActionMasked() == MotionEvent.ACTION_UP && onTooShort != null) {
                        onTooShort.run();
                    }
                }
                return true;
            default:
                return true;
        }
    }

    private void start() {
        if (anim != null) {
            anim.cancel();
        }
        performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
        anim = ValueAnimator.ofFloat(progress, 1f);
        anim.setDuration(Math.max(200, (long) (1300 * (1 - progress))));
        anim.addUpdateListener(a -> {
            progress = (float) a.getAnimatedValue();
            invalidate();
            if (progress >= 1f && !done) {
                done = true;
                performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);
                if (onHeld != null) {
                    onHeld.held();
                }
                postDelayed(this::cancelHold, 400);
            }
        });
        anim.start();
    }

    private void cancelHold() {
        if (anim != null) {
            anim.cancel();
        }
        anim = ValueAnimator.ofFloat(progress, 0f);
        anim.setDuration(220);
        anim.addUpdateListener(a -> {
            progress = (float) a.getAnimatedValue();
            invalidate();
        });
        anim.start();
    }

    @Override
    public boolean performClick() {
        // keyboards and TalkBack: no holding, so the owner asks first
        super.performClick();
        if (askInstead != null) {
            askInstead.run();
        } else if (onHeld != null) {
            onHeld.held();
        }
        return true;
    }

    @Override
    public void onInitializeAccessibilityNodeInfo(AccessibilityNodeInfo info) {
        super.onInitializeAccessibilityNodeInfo(info);
        info.setClassName(android.widget.Button.class.getName());
    }

    @Override
    protected void onDraw(Canvas c) {
        if (progress > 0) {
            float rad = K.dp(8);
            r.set(0, 0, getWidth() * progress, getHeight());
            c.save();
            c.clipRect(r);
            r.set(0, 0, getWidth(), getHeight());
            c.drawRoundRect(r, rad, rad, fill);
            c.restore();
        }
        super.onDraw(c);
    }
}
