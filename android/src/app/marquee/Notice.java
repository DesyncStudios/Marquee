package app.marquee;

import android.app.Activity;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * The answer to every action, in plain words ("Scan started", "Pushed to
 * #now-playing"): a small strip above the tab bar that leaves on its own.
 */
final class Notice {
    private Notice() {
    }

    static void show(Activity a, String text, int color) {
        show(a, text, color, 0);
    }

    /** bottomDp: how far above the bottom edge (the tab bar's height on tab screens). */
    static void show(Activity a, String text, int color, int bottomDp) {
        if (a == null || a.isFinishing()) {
            return;
        }
        ViewGroup content = a.findViewById(android.R.id.content);
        if (content == null) {
            return;
        }
        View old = content.findViewWithTag("marquee-notice");
        if (old != null) {
            content.removeView(old);
        }
        LinearLayout box = K.row(a);
        box.setTag("marquee-notice");
        box.setBackground(K.fill(K.ACTIVE, 12));
        box.setElevation(K.dp(8));
        box.setPadding(K.dp(14), K.dp(12), K.dp(16), K.dp(12));
        box.addView(K.dot(a, color, 7, false), K.margins(K.lp(K.dp(7), K.dp(7)), 0, 0, 10, 0));
        TextView t = K.text(a, text, 14, K.INK, K.MEDIUM);
        K.lineHeight(t, 19);
        box.addView(t, K.lp(0, K.WRAP, 1f));
        box.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        int bottom = K.dp(16 + bottomDp);
        if (a.getWindow() != null && a.getWindow().getDecorView().getRootWindowInsets() != null) {
            bottom += a.getWindow().getDecorView().getRootWindowInsets().getStableInsetBottom();
        }
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM);
        lp.setMargins(K.dp(16), 0, K.dp(16), bottom);
        content.addView(box, lp);
        box.setAlpha(0f);
        box.setTranslationY(K.dp(12));
        box.animate().alpha(1f).translationY(0).setDuration(200).start();
        box.postDelayed(() -> box.animate().alpha(0f).translationY(K.dp(8)).setDuration(220)
                .withEndAction(() -> content.removeView(box)).start(), 3200);
    }
}
