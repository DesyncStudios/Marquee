package app.marquee;

import android.app.AlertDialog;
import android.appwidget.AppWidgetManager;
import android.content.ComponentName;
import android.content.Intent;
import android.net.Uri;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * More: the library, the console's pages (each with a line saying what it's
 * for; they open in the app), and this phone's settings. A sheet over the current tab.
 */
final class MoreSheet {
    private final MainActivity a;
    private FrameLayout host;
    private View dim;
    private ScrollView sheet;
    private boolean open = false;

    MoreSheet(MainActivity a) {
        this.a = a;
    }

    boolean isOpen() {
        return open;
    }

    void open(FrameLayout parent, int bottomInset) {
        if (open) {
            return;
        }
        open = true;
        host = parent;
        dim = new View(a);
        dim.setBackgroundColor(0xB8050608);
        dim.setContentDescription("Close menu");
        dim.setOnClickListener(v -> close());
        host.addView(dim, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));

        sheet = new ScrollView(a);

        sheet.setDefaultFocusHighlightEnabled(false);
        sheet.setVerticalScrollBarEnabled(false);
        sheet.setBackground(sheetBg());
        sheet.setElevation(K.dp(16));
        sheet.setClipToOutline(true);
        LinearLayout c = K.col(a);
        c.setPadding(0, 0, 0, bottomInset + K.dp(12));
        sheet.addView(c);
        build(c);
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(K.MATCH, K.WRAP, Gravity.BOTTOM);
        lp.topMargin = a.topInset() + K.dp(56);
        host.addView(sheet, lp);

        dim.setAlpha(0f);
        dim.animate().alpha(1f).setDuration(220).start();
        sheet.setTranslationY(K.dp(600));
        sheet.post(() -> {
            sheet.setTranslationY(sheet.getHeight());
            sheet.animate().translationY(0).setDuration(320)
                    .setInterpolator(new android.view.animation.DecelerateInterpolator(2.2f)).start();
        });
        sheet.sendAccessibilityEvent(android.view.accessibility.AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED);
    }

    private android.graphics.drawable.Drawable sheetBg() {
        android.graphics.drawable.GradientDrawable g = new android.graphics.drawable.GradientDrawable();
        g.setColor(K.SURFACE);
        float r = K.dp(16);
        g.setCornerRadii(new float[]{r, r, r, r, 0, 0, 0, 0});
        return g;
    }

    void close() {
        if (!open) {
            return;
        }
        open = false;
        final View d = dim, s = sheet;
        d.animate().alpha(0f).setDuration(200).withEndAction(() -> host.removeView(d)).start();
        s.animate().translationY(s.getHeight()).setDuration(220).withEndAction(() -> host.removeView(s)).start();
        a.moreClosed();
    }

    private void build(LinearLayout c) {
        Hub hub = Hub.get(a);
        LinearLayout grab = K.row(a);
        grab.setGravity(Gravity.CENTER);
        View g = new View(a);
        g.setBackground(K.fill(0xFF3A3F4A, 2));
        grab.addView(g, K.lp(K.dp(36), K.dp(4)));
        c.addView(grab, K.margins(K.lp(K.MATCH, K.dp(20)), 0, 4, 0, 0));

        // who we're connected to
        LinearLayout id = K.row(a);
        id.setPadding(K.dp(20), K.dp(8), K.dp(20), K.dp(18));
        LogoView logo = new LogoView(a, 14);
        id.addView(logo, K.lp(K.dp(40), K.dp(40)));
        LinearLayout t = K.col(a);
        TextView name = K.text(a, hub.serverName(), 17, K.INK, K.SEMIBOLD);
        name.setLetterSpacing(-0.03f);
        t.addView(name);
        String host = Uri.parse(Prefs.baseUrl(a)).getHost();
        Uri u = Uri.parse(Prefs.baseUrl(a));
        String addr = (host == null ? Prefs.baseUrl(a) : host) + (u.getPort() > 0 ? ":" + u.getPort() : "");
        t.addView(K.mono(a, addr, 12, K.SUBTLE), K.margins(K.lp(K.WRAP, K.WRAP), 0, 3, 0, 0));
        id.addView(t, K.margins(K.lp(0, K.WRAP, 1f), 12, 0, 8, 0));
        boolean off = hub.offline != null;
        id.addView(K.dot(a, off ? K.WARN : K.OK, 6, false), K.margins(K.lp(K.dp(6), K.dp(6)), 0, 0, 6, 0));
        id.addView(K.text(a, off ? "Offline" : "Connected", 13, off ? K.WARN : K.OK, K.REGULAR));
        c.addView(id);
        c.addView(K.hairline(a));

        c.addView(row(R.drawable.i_library, K.INK, "Library", "Every poster; search any title", "", 0, v -> {
            close();
            LibraryActivity.open(a);
        }, true));
        c.addView(K.hairline(a));

        c.addView(label("Console"));
        c.addView(web(R.drawable.i_chart, "Statistics", "Plays by day, hour, device and library", "/statistics", "", 0));
        c.addView(web(R.drawable.i_users, "Users", "Who watches what; tracking on or off", "/users", "", 0));
        if (hub.hz != null && hub.hz.optBoolean("seerr_configured")) {
            c.addView(web(R.drawable.i_inbox, "Seerr requests", "Approve or decline what people ask for", "/seerr",
                    hub.seerrPending > 0 ? hub.seerrPending + " waiting" : "", K.INFO));
        }
        c.addView(web(R.drawable.i_message, "Discord", "Your bot: set it up, its panels and how they look", "/discord", "", 0));
        c.addView(web(R.drawable.i_megaphone, "Broadcast", "Send a pop-up to everyone watching", "/broadcast", "", 0));
        c.addView(web(R.drawable.i_settings, "Settings", "Jellyfin, drives, backups, sign-in", "/settings", "", 0));

        View div = K.hairline(a);
        c.addView(div, K.margins(K.lp(K.MATCH, Math.max(1, K.dp(1))), 20, 8, 20, 0));
        c.addView(label("This phone"));
        c.addView(row(R.drawable.i_link, K.MUTED, "Server address", "Switch between home and away", "", 0, v -> {
            close();
            a.startActivity(new Intent(a, SetupActivity.class));
        }, false));
        c.addView(row(R.drawable.i_layers, K.MUTED, "Add a widget", "Put Marquee on your home screen", "", 0, v -> addWidget(), false));
        c.addView(row(R.drawable.i_info, K.MUTED, "About Marquee", "Version, licences, who makes it", BuildInfo.VERSION, K.SUBTLE, v -> {
            close();
            AboutActivity.open(a);
        }, true));
        final LinearLayout signOut = row(R.drawable.i_signout, K.MUTED, "Sign out", "This phone and its widgets", "", 0, v -> signOut(), false);
        signOut.setVisibility(View.GONE);
        c.addView(signOut);
        // only when Marquee has a password
        new Thread(() -> {
            boolean enabled;
            try {
                enabled = Api.get(a, "/api/auth/status").optBoolean("enabled");
            } catch (Exception e) {
                enabled = false;
            }
            final boolean show = enabled;
            signOut.post(() -> signOut.setVisibility(show ? View.VISIBLE : View.GONE));
        }, "marquee-auth-status").start();
    }

    private TextView label(String s) {
        TextView t = K.text(a, s, 12, K.SUBTLE, K.REGULAR);
        t.setPadding(K.dp(20), K.dp(14), K.dp(20), K.dp(2));
        return t;
    }

    private LinearLayout web(int icon, String title, String desc, final String path, String note, int noteColor) {
        return row(icon, K.MUTED, title, desc, note, noteColor, v -> {
            close();
            WebActivity.open(a, path, title);
        }, true);
    }

    private LinearLayout row(int icon, int iconColor, String title, String desc, String note, int noteColor,
                             View.OnClickListener l, boolean chevron) {
        LinearLayout r = K.row(a);
        r.setMinimumHeight(K.dp(60));
        r.setPadding(K.dp(20), K.dp(8), K.dp(16), K.dp(8));
        r.addView(K.icon(a, icon, 20, iconColor));
        LinearLayout t = K.col(a);
        t.addView(K.text(a, title, 15, K.INK, K.REGULAR));
        TextView d = K.text(a, desc, 12, K.SUBTLE, K.REGULAR);
        K.one(d);
        t.addView(d, K.margins(K.lp(K.MATCH, K.WRAP), 0, 3, 0, 0));
        r.addView(t, K.margins(K.lp(0, K.WRAP, 1f), 14, 0, 8, 0));
        if (note != null && !note.isEmpty()) {
            r.addView(K.mono(a, note, 12, noteColor == 0 ? K.SUBTLE : noteColor), K.margins(K.lp(K.WRAP, K.WRAP), 0, 0, 6, 0));
        }
        if (chevron) {
            r.addView(K.icon(a, R.drawable.i_chevron, 16, K.FAINT));
        }
        r.setContentDescription(title + ". " + desc + (note == null || note.isEmpty() ? "" : ". " + note));
        r.setOnClickListener(l);
        K.ripple(r);
        return r;
    }

    private void addWidget() {
        final AppWidgetManager m = AppWidgetManager.getInstance(a);
        final Class<?>[] kinds = {NowPlayingWidget.class, StatsWidget.class, RecentlyAddedWidget.class, QuickControlsWidget.class};
        String[] names = {"Now playing: the poster, title and play-head", "Server stats: watching, Mb/s, plays, drives",
                "Recently added: the newest posters", "Server controls: scan, back up, restart, refresh"};
        if (!m.isRequestPinAppWidgetSupported()) {
            new AlertDialog.Builder(a, R.style.Theme_Marquee_Dialog)
                    .setTitle("Add a widget")
                    .setMessage("Long-press an empty spot on your home screen, tap Widgets, and find Marquee. There are four: Now playing, Server stats, Recently added and Server controls.")
                    .setPositiveButton(android.R.string.ok, null).show();
            return;
        }
        new AlertDialog.Builder(a, R.style.Theme_Marquee_Dialog)
                .setTitle("Add a widget")
                .setItems(names, (d, which) -> {
                    m.requestPinAppWidget(new ComponentName(a, kinds[which]), null, null);
                    close();
                })
                .setNegativeButton(android.R.string.cancel, null).show();
    }

    private void signOut() {
        new AlertDialog.Builder(a, R.style.Theme_Marquee_Dialog)
                .setTitle("Sign out?")
                .setMessage("This phone and its widgets will need Marquee's password again.")
                .setPositiveButton("Sign out", (d, w) -> {
                    close();
                    Hub.get(a).act(() -> Api.logout(a), err -> {
                        Hub.get(a).clear();
                        a.startActivity(new Intent(a, SignInActivity.class));
                    });
                })
                .setNegativeButton(android.R.string.cancel, null).show();
    }
}
