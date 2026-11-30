package app.marquee;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Insets;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * Marquee's native app: five tabs (Home, Live, Activity, Discord, Server) fed
 * by Marquee's API. The console's deeper pages open in WebActivity.
 */
public class MainActivity extends Activity implements Hub.Listener {
    public static final String EXTRA_PATH = "path";
    public static final String EXTRA_TAB = "tab";
    static final int HOME = 0, LIVE = 1, ACTIVITY = 2, DISCORD = 3, SERVER = 4;

    private FrameLayout content;
    private BottomNav nav;
    private LoadLine loadLine;
    private View statusScrim;
    private LinearLayout offlineBar;
    private TextView offlineText, changeAddress, retryButton, signInButton;
    private final Screen[] screens = new Screen[5];
    private int current = -1;
    private int top = 0, bottom = 0;
    private Hub hub;
    private MoreSheet more;
    private boolean refreshing = false;
    private boolean signInShown = false;
    private long lastWidgetPush = 0;
    private Object backCallback;
    private boolean backRegistered = false;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (!Prefs.configured(this)) {
            startActivity(new Intent(this, SetupActivity.class));
            finish();
            return;
        }
        K.init(this);
        Ui.edgeToEdgeWindow(this);
        hub = Hub.get(this);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(K.GROUND);
        content = new FrameLayout(this);
        root.addView(content, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));
        nav = new BottomNav(this);
        root.addView(nav, new FrameLayout.LayoutParams(K.MATCH, K.WRAP, Gravity.BOTTOM));
        // behind the status bar: graphite, so scrolled content never runs under the clock
        statusScrim = new View(this);
        statusScrim.setBackgroundColor(0xF20B0C0F);
        root.addView(statusScrim, new FrameLayout.LayoutParams(K.MATCH, 0, Gravity.TOP));
        loadLine = new LoadLine(this);
        root.addView(loadLine, new FrameLayout.LayoutParams(K.MATCH, K.dp(2), Gravity.TOP));
        FrameLayout.LayoutParams ob = new FrameLayout.LayoutParams(K.MATCH, K.WRAP, Gravity.BOTTOM);
        ob.setMargins(K.dp(12), 0, K.dp(12), K.dp(61 + 10));
        root.addView(buildOfflineBar(), ob);
        setContentView(root);

        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                top = i.top;
                bottom = i.bottom;
                v.setPadding(i.left, 0, i.right, 0);
            } else {
                top = insets.getSystemWindowInsetTop();
                bottom = insets.getSystemWindowInsetBottom();
            }
            nav.setPadding(0, 0, 0, bottom);
            statusScrim.getLayoutParams().height = top;
            statusScrim.requestLayout();
            content.setPadding(0, 0, 0, K.dp(61) + bottom);
            ((FrameLayout.LayoutParams) loadLine.getLayoutParams()).topMargin = top;
            loadLine.requestLayout();
            ((FrameLayout.LayoutParams) offlineBar.getLayoutParams()).bottomMargin = K.dp(61 + 10) + bottom;
            offlineBar.requestLayout();
            for (Screen s : screens) {
                if (s != null) {
                    s.insets(top);
                }
            }
            return insets;
        });
        nav.setOnSelect((tab, again) -> {
            if (again) {
                screens[tab].scrollTop();
            } else {
                show(tab);
            }
        });

        int tab = saved != null ? saved.getInt(EXTRA_TAB, HOME) : HOME;
        show(tab);
        handle(getIntent(), saved == null);
    }

    private View buildOfflineBar() {
        offlineBar = K.row(this);
        offlineBar.setBackground(K.fill(K.ACTIVE, 12));
        offlineBar.setElevation(K.dp(6));
        offlineBar.setPadding(K.dp(14), K.dp(8), K.dp(4), K.dp(8));
        offlineBar.setVisibility(View.GONE);
        offlineBar.addView(K.dot(this, K.WARN, 7, false), K.margins(K.lp(K.dp(7), K.dp(7)), 0, 0, 10, 0));
        offlineText = K.text(this, "", 13, K.INK, K.REGULAR);
        K.lineHeight(offlineText, 18);
        offlineBar.addView(offlineText, K.lp(0, K.WRAP, 1f));
        changeAddress = K.button(this, "Change", K.QUIET, 0);
        changeAddress.setTextColor(K.SIGNAL);
        changeAddress.setContentDescription("Change Marquee's address");
        changeAddress.setOnClickListener(v -> startActivity(new Intent(this, SetupActivity.class)));
        offlineBar.addView(changeAddress, K.lp(K.WRAP, K.dp(40)));
        retryButton = K.button(this, "Retry", K.QUIET, 0);
        retryButton.setTextColor(K.SIGNAL);
        retryButton.setOnClickListener(v -> {
            refreshing(true);
            hub.refreshAll(() -> refreshing(false));
        });
        offlineBar.addView(retryButton, K.lp(K.WRAP, K.dp(40)));
        // signed out (the sign-in screen was closed with Back): the way back in
        signInButton = K.button(this, "Sign in", K.QUIET, 0);
        signInButton.setTextColor(K.SIGNAL);
        signInButton.setVisibility(View.GONE);
        signInButton.setOnClickListener(v -> startActivity(new Intent(this, SignInActivity.class)));
        offlineBar.addView(signInButton, K.lp(K.WRAP, K.dp(40)));
        offlineBar.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        return offlineBar;
    }

    int topInset() {
        return top;
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        handle(intent, true);
    }

    /** Widgets and shortcuts: a tab, an item page, or a console page. */
    private void handle(Intent intent, boolean fresh) {
        if (intent == null || !fresh) {
            return;
        }
        if (intent.hasExtra(EXTRA_TAB)) {
            show(intent.getIntExtra(EXTRA_TAB, HOME));
        }
        String path = intent.getStringExtra(EXTRA_PATH);
        intent.removeExtra(EXTRA_PATH);
        if (path == null || !path.startsWith("/") || path.startsWith("//")) {
            return;
        }
        if (path.startsWith("/item/")) {
            ItemActivity.open(this, path.substring(6), null, null);
        } else if (path.equals("/live")) {
            show(LIVE);
        } else {
            WebActivity.open(this, path, null);
        }
    }

    void show(int tab) {
        if (tab < 0 || tab > 4) {
            tab = HOME;
        }
        if (tab == current) {
            return;
        }
        if (screens[tab] == null) {
            screens[tab] = make(tab);
        }
        final Screen next = screens[tab];
        View nv = next.view();
        if (nv.getParent() == null) {
            content.addView(nv, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));
        }
        final Screen prev = current >= 0 ? screens[current] : null;
        current = tab;
        nav.select(tab);
        nv.setVisibility(View.VISIBLE);
        nv.bringToFront();
        if (prev != null) {
            prev.visible = false;
            prev.onHide();
            final View pv = prev.view();
            if (K.motion()) {
                nv.setAlpha(0f);
                nv.setTranslationY(K.dp(8));
                nv.animate().alpha(1f).translationY(0).setDuration(200).start();
                pv.animate().alpha(0f).setDuration(140).withEndAction(() -> {
                    if (prev != screens[current]) {
                        pv.setVisibility(View.INVISIBLE);
                    }
                    pv.setAlpha(1f);
                }).start();
            } else {
                pv.setVisibility(View.INVISIBLE);
            }
        }
        next.visible = true;
        next.onShow();
        updateBack();
    }

    private Screen make(int tab) {
        switch (tab) {
            case LIVE:
                return new LiveScreen(this);
            case ACTIVITY:
                return new ActivityScreen(this);
            case DISCORD:
                return new DiscordScreen(this);
            case SERVER:
                return new ServerScreen(this);
            default:
                return new HomeScreen(this);
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putInt(EXTRA_TAB, Math.max(0, current));
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (hub == null) {
            return;
        }
        hub.listen(this);
        hub.start();
        onHub(Hub.STATE | Hub.SESSIONS);
        long now = System.currentTimeMillis();
        if (now - lastWidgetPush > 20000) {
            lastWidgetPush = now;
            Widgets.refreshAll(this);
        }
        // back from Android's "Install unknown apps" with installs allowed: on to the install screen
        Updater u = Updater.get();
        if (u.state == Updater.State.NEEDS_PERMISSION && u.canInstall(this)) {
            u.install(this);
        }
        new Thread(() -> {
            Updater.cleanup(getApplicationContext());
            Updates.checkIfDue(getApplicationContext());
        }, "marquee-updates").start();
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (hub != null) {
            hub.unlisten(this);
            hub.stop();
        }
        CookieManager.getInstance().flush();
    }

    void refreshing(boolean on) {
        refreshing = on;
        loadLine.show(on || (hub != null && hub.loading() && hub.refreshedAt == 0));
    }

    @Override
    public void onHub(int what) {
        if ((what & Hub.AUTH) != 0 && hub.needsSignIn && !signInShown) {
            signInShown = true;
            startActivity(new Intent(this, SignInActivity.class));
        }
        if (!hub.needsSignIn) {
            signInShown = false;
        }
        nav.setLiveCount(hub.sessions.size());
        loadLine.show(refreshing || (hub.loading() && hub.refreshedAt == 0));
        boolean signedOut = hub.needsSignIn;
        boolean off = signedOut || hub.offline != null;
        if (signedOut) {
            offlineText.setText(hub.dash != null ? "You're signed out of Marquee. Showing its last update." : "You're signed out of Marquee.");
            changeAddress.setVisibility(View.GONE);
            retryButton.setVisibility(View.GONE);
            signInButton.setVisibility(View.VISIBLE);
        } else if (off) {
            offlineText.setText(hub.dash != null ? "Can't reach Marquee. Showing its last update." : hub.offline);
            changeAddress.setVisibility(hub.dash == null ? View.VISIBLE : View.GONE);
            retryButton.setVisibility(View.VISIBLE);
            signInButton.setVisibility(View.GONE);
        }
        if (off != (offlineBar.getVisibility() == View.VISIBLE)) {
            offlineBar.setVisibility(off ? View.VISIBLE : View.GONE);
        }
        for (Screen s : screens) {
            if (s != null && s.root != null) {
                s.onHub(what);
            }
        }
    }

    @Override
    public void onTick() {
        if (current >= 0 && screens[current] != null) {
            screens[current].onTick();
        }
    }

    // --------------------------------------------------------------- More
    void openMore() {
        if (more == null) {
            more = new MoreSheet(this);
        }
        more.open((FrameLayout) content.getParent(), bottom);
        updateBack();
    }

    void moreClosed() {
        updateBack();
    }

    int bottomInset() {
        return bottom;
    }

    // --------------------------------------------------------------- back
    private boolean wantsBack() {
        return (more != null && more.isOpen()) || current != HOME;
    }

    private void goBack() {
        if (more != null && more.isOpen()) {
            more.close();
        } else if (current != HOME) {
            show(HOME);
        }
        updateBack();
    }

    /** Back closes More, then returns to Home, then leaves (with the system's own animation). */
    void updateBack() {
        if (Build.VERSION.SDK_INT < 33) {
            return;
        }
        boolean want = wantsBack();
        if (want == backRegistered) {
            return;
        }
        if (backCallback == null) {
            backCallback = (android.window.OnBackInvokedCallback) this::goBack;
        }
        android.window.OnBackInvokedCallback cb = (android.window.OnBackInvokedCallback) backCallback;
        if (want) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, cb);
        } else {
            getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(cb);
        }
        backRegistered = want;
    }

    @Override
    public void onBackPressed() {
        if (wantsBack()) {
            goBack();
        } else {
            super.onBackPressed();
        }
    }

    static void ensureTransparentBars(Activity a) {
        a.getWindow().setStatusBarColor(Color.TRANSPARENT);
        a.getWindow().setNavigationBarColor(Color.TRANSPARENT);
    }
}
