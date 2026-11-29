package app.marquee;

import android.content.Context;
import android.content.res.ColorStateList;
import android.text.SpannableStringBuilder;
import android.view.Gravity;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * The tab bar: Home, Live, Activity, Discord, Server. The selected tab gets the
 * logo's short cyan bar; Live shows a cyan count while someone watches.
 */
final class BottomNav extends LinearLayout {
    interface OnSelect {
        void select(int tab, boolean again);
    }

    static final String[] LABELS = {"Home", "Live", "Activity", "Discord", "Server"};
    static final int[] ICONS = {R.drawable.i_home, R.drawable.i_live, R.drawable.i_activity, R.drawable.i_message, R.drawable.i_server};

    private final View[] bars = new View[5];
    private final ImageView[] icons = new ImageView[5];
    private final TextView[] labels = new TextView[5];
    private final LinearLayout[] items = new LinearLayout[5];
    private int selected = -1;
    private int liveCount = 0;
    private OnSelect onSelect;

    BottomNav(Context c) {
        super(c);
        setOrientation(VERTICAL);
        setBackgroundColor(K.GROUND);
        addView(K.hairline(c));
        LinearLayout row = new LinearLayout(c);
        row.setOrientation(HORIZONTAL);
        row.setPadding(K.dp(6), 0, K.dp(6), 0);
        addView(row, K.lp(K.MATCH, K.dp(60)));
        for (int i = 0; i < 5; i++) {
            final int tab = i;
            LinearLayout it = new LinearLayout(c);
            it.setOrientation(VERTICAL);
            it.setGravity(Gravity.CENTER_HORIZONTAL);
            View bar = new View(c);
            bar.setBackground(K.fill(K.SIGNAL, 1));
            bar.setScaleX(0f);
            it.addView(bar, K.margins(K.lp(K.dp(16), K.dp(2)), 0, 0, 0, 9));
            ImageView ic = new ImageView(c);
            ic.setImageResource(ICONS[i]);
            ic.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            it.addView(ic, K.lp(K.dp(22), K.dp(22)));
            TextView t = K.text(c, LABELS[i], 11, K.SUBTLE, K.MEDIUM);
            it.addView(t, K.margins(K.lp(K.WRAP, K.WRAP), 0, 5, 0, 0));
            it.setOnClickListener(v -> {
                if (onSelect != null) {
                    onSelect.select(tab, tab == selected);
                }
            });
            K.ripple(it, 12);
            row.addView(it, K.lp(0, K.MATCH, 1f));
            bars[i] = bar;
            icons[i] = ic;
            labels[i] = t;
            items[i] = it;
        }
        paint(false);
    }

    void setOnSelect(OnSelect s) {
        onSelect = s;
    }

    void select(int tab) {
        if (tab == selected) {
            return;
        }
        selected = tab;
        paint(true);
    }

    void setLiveCount(int n) {
        if (n == liveCount) {
            return;
        }
        liveCount = n;
        paint(false);
    }

    private void paint(boolean animate) {
        for (int i = 0; i < 5; i++) {
            boolean on = i == selected;
            int col = on ? K.INK : K.SUBTLE;
            icons[i].setImageTintList(ColorStateList.valueOf(col));
            labels[i].setTextColor(col);
            labels[i].setTypeface(on ? K.SEMIBOLD : K.MEDIUM);
            if (i == 1 && liveCount > 0) {
                SpannableStringBuilder b = new SpannableStringBuilder("Live ");
                K.add(b, String.valueOf(liveCount), K.SIGNAL, K.MONO);
                labels[i].setText(b);
            } else {
                labels[i].setText(LABELS[i]);
            }
            String desc = LABELS[i] + (i == 1 && liveCount > 0 ? ", " + liveCount + " watching" : "");
            items[i].setContentDescription(desc);
            items[i].setSelected(on);
            float target = on ? 1f : 0f;
            if (animate && K.motion()) {
                bars[i].animate().scaleX(target).setDuration(220).start();
            } else {
                bars[i].setScaleX(target);
            }
        }
    }
}
