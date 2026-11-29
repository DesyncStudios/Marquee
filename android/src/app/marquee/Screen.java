package app.marquee;

import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/** One tab: built once, fed by the Hub, pull-to-refresh, its own header. */
abstract class Screen implements Hub.Listener {
    final MainActivity a;
    final Hub hub;
    View root;
    RefreshScroll scroll;
    LinearLayout col;
    boolean visible = false;

    Screen(MainActivity a) {
        this.a = a;
        this.hub = Hub.get(a);
    }

    final View view() {
        if (root == null) {
            root = build();
            insets(a.topInset());
        }
        return root;
    }

    abstract View build();

    /** The standard page: a pull-to-refresh column. */
    RefreshScroll page() {
        scroll = new RefreshScroll(a);
        col = K.col(a);
        scroll.addView(col, new FrameLayout.LayoutParams(K.MATCH, K.WRAP));
        scroll.setOnRefresh(this::onRefresh);
        return scroll;
    }

    void insets(int top) {
        if (col != null) {
            col.setPadding(0, top, 0, K.dp(36));
        }
    }

    /** Title, a mono line under it, and the ••• button that opens More. */
    LinearLayout header(String title, View sub) {
        LinearLayout h = K.row(a);
        h.setGravity(Gravity.TOP);
        h.setPadding(K.dp(20), K.dp(18), K.dp(12), 0);
        LinearLayout t = K.col(a);
        TextView tt = K.pageTitle(a, title);
        tt.setAccessibilityHeading(true);
        t.addView(tt);
        if (sub != null) {
            t.addView(sub, K.margins(K.lp(K.WRAP, K.WRAP), 0, 6, 0, 0));
        }
        h.addView(t, K.lp(0, K.WRAP, 1f));
        h.addView(K.iconButton(a, R.drawable.i_more, "More", v -> a.openMore()));
        return h;
    }

    /** A mono status line with a leading dot. */
    static LinearLayout statusLine(android.content.Context c, View dot, TextView text) {
        LinearLayout r = K.row(c);
        r.addView(dot, K.margins(K.lp(K.dp(6), K.dp(6)), 0, 0, 8, 0));
        r.addView(text, K.lp(K.WRAP, K.WRAP));
        return r;
    }

    void onShow() {
    }

    void onHide() {
    }

    @Override
    public void onHub(int what) {
    }

    @Override
    public void onTick() {
    }

    void onRefresh() {
        a.refreshing(true);
        hub.refreshAll(() -> a.refreshing(false));
    }

    void scrollTop() {
        if (scroll != null) {
            scroll.smoothScrollTo(0, 0);
        }
    }

    /** Section padding helper: content with the 20 dp side gutter. */
    static LinearLayout.LayoutParams gutter(int top) {
        LinearLayout.LayoutParams p = K.lp(K.MATCH, K.WRAP);
        p.setMargins(K.dp(20), K.dp(top), K.dp(20), 0);
        return p;
    }

    /** "Nothing here yet" in plain words, with an icon. */
    static LinearLayout empty(android.content.Context c, int icon, String title, String text) {
        LinearLayout l = K.col(c);
        l.setGravity(Gravity.CENTER_HORIZONTAL);
        l.setPadding(K.dp(24), K.dp(28), K.dp(24), K.dp(28));
        l.addView(K.icon(c, icon, 28, K.SUBTLE));
        TextView t = K.text(c, title, 16, K.INK, K.SEMIBOLD);
        t.setGravity(Gravity.CENTER);
        l.addView(t, K.margins(K.lp(K.WRAP, K.WRAP), 0, 12, 0, 0));
        TextView s = K.text(c, text, 14, K.SUBTLE, K.REGULAR);
        s.setGravity(Gravity.CENTER);
        K.lineHeight(s, 20);
        l.addView(s, K.margins(K.lp(K.WRAP, K.WRAP), 0, 6, 0, 0));
        return l;
    }
}
