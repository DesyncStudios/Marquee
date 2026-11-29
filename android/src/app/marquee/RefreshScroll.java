package app.marquee;

import android.annotation.SuppressLint;
import android.content.Context;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.widget.ScrollView;

/** A scrolling page you can pull down to refresh (the framework has no SwipeRefreshLayout). */
final class RefreshScroll extends ScrollView {
    interface OnRefresh {
        void refresh();
    }

    private OnRefresh onRefresh;
    private float downY, startY;
    private boolean pulling = false;
    private float pulled = 0f;
    private final int slop;
    private final float threshold = K.dp(72);

    RefreshScroll(Context c) {
        super(c);
        slop = ViewConfiguration.get(c).getScaledTouchSlop();
        setFillViewport(true);
        setVerticalScrollBarEnabled(false);
        setClipToPadding(false);
        // keyboards and D-pads still scroll it, without a grey highlight over the whole page
        setDefaultFocusHighlightEnabled(false);
    }

    void setOnRefresh(OnRefresh r) {
        onRefresh = r;
    }

    @Override
    public boolean onInterceptTouchEvent(MotionEvent e) {
        if (e.getActionMasked() == MotionEvent.ACTION_DOWN) {
            downY = e.getY();
            pulling = false;
        } else if (e.getActionMasked() == MotionEvent.ACTION_MOVE && onRefresh != null
                && getScrollY() == 0 && e.getY() - downY > slop) {
            pulling = true;
            startY = e.getY();
            return true;
        }
        return super.onInterceptTouchEvent(e);
    }

    @SuppressLint("ClickableViewAccessibility")
    @Override
    public boolean onTouchEvent(MotionEvent e) {
        View child = getChildCount() > 0 ? getChildAt(0) : null;
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                downY = e.getY();
                break;
            case MotionEvent.ACTION_MOVE:
                if (!pulling && onRefresh != null && getScrollY() == 0 && e.getY() - downY > slop) {
                    pulling = true;
                    startY = e.getY();
                }
                if (pulling && child != null) {
                    float d = Math.max(0, e.getY() - startY);
                    pulled = (float) (threshold * 1.6 * (1 - Math.exp(-d / (threshold * 2.2))));
                    child.setTranslationY(pulled);
                    return true;
                }
                break;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                if (pulling) {
                    pulling = false;
                    if (child != null) {
                        child.animate().translationY(0).setDuration(260)
                                .setInterpolator(new android.view.animation.DecelerateInterpolator(2f)).start();
                    }
                    if (pulled >= threshold * 0.9f && onRefresh != null) {
                        performHapticFeedback(android.view.HapticFeedbackConstants.CONTEXT_CLICK);
                        onRefresh.refresh();
                    }
                    pulled = 0f;
                    return true;
                }
                break;
            default:
                break;
        }
        return super.onTouchEvent(e);
    }
}
