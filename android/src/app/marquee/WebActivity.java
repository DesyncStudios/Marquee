package app.marquee;

import android.app.Activity;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.IOException;

/**
 * A page of Marquee's console (Settings, Statistics, Users, Seerr…) under a
 * native top bar. The pages are the app's own copy of the console, served on
 * the phone by ConsoleServer; only their data comes from Marquee, through the
 * app's sign-in. The app never shows a page a Marquee server serves. The
 * console's own menu and tab bar are hidden here, so the app's Back and top bar
 * are the only navigation. The pages can reach the app through
 * window.MarqueeApp; links that leave Marquee (Jellyfin, Discord, IMDb) open in
 * the phone's browser or their app.
 */
public class WebActivity extends Activity implements ConsoleServer.Listener {
    static final String EXTRA_PATH = "path", EXTRA_TITLE = "title";
    private static final int FILE_CHOOSER = 42, SIGN_IN = 43;
    private static final String MESSAGE = "/__message";
    private static boolean newerShown = false;

    // In the app, the native bars replace the console's own navigation. From 861 px wide (a phone
    // on its side, a tablet) the console is a two-column app frame: with its sidebar gone, the page
    // takes the whole width (else it drops into the sidebar's column), and its desktop top bar goes too.
    private static final String APP_CSS = ".mobile-bar,.tabbar,#tabbar,.sidebar,#nav-backdrop{display:none!important}"
            + ".content{padding-top:12px!important;padding-bottom:calc(28px + env(safe-area-inset-bottom))!important}"
            + "html,body{background:#0B0C0F}"
            + "@media (min-width:861px){.app{grid-template-columns:minmax(0,1fr)!important}.topbar{display:none!important}}";

    private WebView web;
    private LoadLine line;
    private TextView titleView;
    private ValueCallback<Uri[]> fileCallback;
    private volatile String currentUrl = "";
    private Object backCallback;
    private boolean backRegistered = false;
    private boolean signInAsked = false;
    private String fixedTitle;
    private String startPath = "/";
    private ConsoleServer console;

    static void open(Activity a, String path, String title) {
        a.startActivity(new Intent(a, WebActivity.class).putExtra(EXTRA_PATH, path).putExtra(EXTRA_TITLE, title));
    }

    /** Opens a link that leaves Marquee in the phone's browser (or the app that handles it). */
    static void outside(Activity a, String url) {
        try {
            a.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (ActivityNotFoundException ignored) {
            Notice.show(a, "Nothing on this phone can open that link.", K.WARN);
        }
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        K.init(this);
        Ui.edgeToEdgeWindow(this);
        fixedTitle = getIntent().getStringExtra(EXTRA_TITLE);

        LinearLayout root = K.col(this);
        root.setBackgroundColor(K.GROUND);
        LinearLayout bar = K.row(this);
        bar.setPadding(K.dp(8), 0, K.dp(4), K.dp(6));
        bar.addView(K.iconButton(this, R.drawable.i_back, "Back", v -> back()));
        LinearLayout t = K.col(this);
        titleView = K.text(this, fixedTitle == null ? "Marquee" : fixedTitle, 17, K.INK, K.SEMIBOLD);
        titleView.setLetterSpacing(-0.02f);
        K.one(titleView);
        titleView.setAccessibilityHeading(true);
        t.addView(titleView);
        TextView subView = K.mono(this, "Marquee console", 11, K.SUBTLE);
        t.addView(subView, K.margins(K.lp(K.WRAP, K.WRAP), 0, 2, 0, 0));
        bar.addView(t, K.margins(K.lp(0, K.WRAP, 1f), 4, 0, 0, 0));
        bar.addView(K.iconButton(this, R.drawable.i_refresh, "Reload", v -> reload()));
        root.addView(bar);
        FrameLayout lineBox = new FrameLayout(this);
        lineBox.setBackgroundColor(K.LINE);
        line = new LoadLine(this);
        lineBox.addView(line, new FrameLayout.LayoutParams(K.MATCH, K.dp(2)));
        root.addView(lineBox, K.lp(K.MATCH, Math.max(1, K.dp(1))));
        web = new WebView(this);
        web.setBackgroundColor(K.GROUND);
        // no scrollbars anywhere (the console hides its own; these are the web view's, drawn while a page scrolls)
        web.setVerticalScrollBarEnabled(false);
        web.setHorizontalScrollBarEnabled(false);
        root.addView(web, K.lp(K.MATCH, 0, 1f));
        setContentView(root);
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top + K.dp(6), i.right, i.bottom);
            } else {
                v.setPadding(0, insets.getSystemWindowInsetTop() + K.dp(6), 0, insets.getSystemWindowInsetBottom());
            }
            return insets;
        });

        CookieManager.getInstance().setAcceptCookie(true);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setSupportZoom(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        // The app's user agent, on every request the pages make (ConsoleServer passes it on to Marquee).
        s.setUserAgentString(s.getUserAgentString() + " MarqueeAndroid/" + BuildInfo.VERSION);
        web.addJavascriptInterface(new Bridge(), "MarqueeApp");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                if (console != null && console.owns(u)) {
                    if ("/login".equals(u.getPath())) {
                        askSignIn(); // the console's "sign in again" (a 401, or after Sign out): the app's own screen
                        return true;
                    }
                    return false;
                }
                if (isServer(u)) {
                    // the server's own address: never its pages; the same page from the app's copy instead
                    if ("/login".equals(u.getPath())) {
                        askSignIn();
                    } else if (console != null) {
                        String q = u.getEncodedQuery();
                        view.loadUrl(console.url((u.getEncodedPath() == null ? "/" : u.getEncodedPath()) + (q != null ? "?" + q : "")));
                    }
                    return true;
                }
                outside(WebActivity.this, u.toString());
                return true;
            }

            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
                // nothing in these pages talks to the server directly: its data comes through the app
                if (isServer(req.getUrl())) {
                    return new WebResourceResponse("text/plain", "utf-8", 403, "Forbidden", null, new ByteArrayInputStream(new byte[0]));
                }
                return null;
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                currentUrl = url == null ? "" : url;
                line.show(true);
            }

            @Override
            public void onPageCommitVisible(WebView view, String url) {
                inject();
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                inject();
                line.show(false);
                retitle(url);
            }

            @Override
            public void doUpdateVisitedHistory(WebView view, String url, boolean isReload) {
                updateBack();
                retitle(url); // the console changes page without loading one
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) {
                    showProblem("Can't open this page", "Marquee's console didn't open in the app. Try again.");
                }
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int p) {
                if (p >= 100) {
                    line.show(false);
                }
            }

            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> cb, FileChooserParams params) {
                if (fileCallback != null) {
                    fileCallback.onReceiveValue(null);
                }
                fileCallback = cb;
                try {
                    startActivityForResult(params.createIntent(), FILE_CHOOSER);
                    return true;
                } catch (ActivityNotFoundException e) {
                    fileCallback = null;
                    Notice.show(WebActivity.this, "No file picker on this phone.", K.WARN);
                    return false;
                }
            }
        });
        // backups and exports: straight from Marquee with the app's sign-in, into Downloads
        web.setDownloadListener((url, ua, disposition, mime, length) -> {
            Uri u = Uri.parse(url);
            boolean ours = console != null && console.owns(u);
            String from = url;
            if (ours) {
                String q = u.getEncodedQuery();
                from = Prefs.baseUrl(this) + u.getEncodedPath() + (q != null ? "?" + q : "");
            }
            try {
                DownloadManager.Request r = new DownloadManager.Request(Uri.parse(from));
                if (ours) {
                    String cookie = Api.cookie(this);
                    if (cookie != null && !cookie.isEmpty()) {
                        r.addRequestHeader("Cookie", cookie);
                    }
                    if (!Prefs.key(this).isEmpty()) {
                        r.addRequestHeader("x-api-token", Prefs.key(this));
                    }
                }
                r.addRequestHeader("User-Agent", ua);
                String name = URLUtil.guessFileName(from, disposition, mime);
                r.setTitle(name);
                r.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                r.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
                ((DownloadManager) getSystemService(DOWNLOAD_SERVICE)).enqueue(r);
                Notice.show(this, "Downloading " + name, K.OK);
            } catch (Exception e) {
                if (ours) {
                    Notice.show(this, "Couldn't download that file. Try again.", K.WARN);
                } else {
                    outside(this, url);
                }
            }
        });

        try {
            console = ConsoleServer.get(this);
        } catch (IOException e) {
            console = null;
        }
        String path = saved != null ? saved.getString(EXTRA_PATH) : getIntent().getStringExtra(EXTRA_PATH);
        startPath = path != null && path.startsWith("/") && !path.startsWith("//") ? path : "/";
        start();
    }

    /** Checks the Marquee this app is connected to, then opens the page from the app's copy of the console. */
    private void start() {
        if (console == null) {
            showProblem("Can't open the console", "Marquee's console couldn't start on this phone. Close the app and open it again.");
            return;
        }
        line.show(true);
        final String base = Prefs.baseUrl(this);
        new Thread(() -> {
            JSONObject id = null;
            boolean reached = true;
            try {
                id = Api.identity(this, base);
            } catch (IOException e) {
                reached = false;
            }
            final JSONObject identity = id;
            final boolean ok = reached;
            runOnUiThread(() -> {
                if (isFinishing() || isDestroyed()) {
                    return;
                }
                if (!ok) {
                    showProblem("Can't reach Marquee", "Nothing answered at <code>" + escape(base) + "</code>.</p>"
                            + "<p>At home, check this phone is on the same Wi-Fi. Away from home, use Marquee's Cloudflare or Tailscale address.");
                    return;
                }
                if (Api.tooOld(identity)) {
                    showProblem("This Marquee server needs an update", "The app's console needs a newer Marquee than the one at <code>"
                            + escape(base) + "</code>.</p><p>Update Marquee where it runs, then try again.");
                    return;
                }
                if (Api.newer(identity) && !newerShown) {
                    newerShown = true;
                    Notice.show(this, getString(R.string.setup_newer), K.INFO);
                }
                console.admit();
                // a Marquee that hasn't been set up yet gets its setup first, as the server itself would do
                web.loadUrl(console.url(identity.optBoolean("setup_needed") ? "/setup" : startPath));
            });
        }, "marquee-console-open").start();
    }

    private void reload() {
        Uri u = Uri.parse(currentUrl);
        if (console != null && console.owns(u) && !MESSAGE.equals(u.getPath())) {
            console.admit();
            web.reload();
        } else {
            start();
        }
    }

    private void inject() {
        web.evaluateJavascript("(function(){var s=document.getElementById('mq-app-css');if(!s){s=document.createElement('style');"
                + "s.id='mq-app-css';(document.head||document.documentElement).appendChild(s);}s.textContent=" + jsString(APP_CSS) + ";})()", null);
    }

    /** The top bar names the console page that's showing (its own title is the same on every page). */
    private void retitle(String url) {
        Uri u = Uri.parse(url == null ? "" : url);
        if (console == null || !console.owns(u) || MESSAGE.equals(u.getPath())) {
            return;
        }
        String p = u.getPath() == null ? "/" : u.getPath();
        String name;
        switch (p) {
            case "/": name = "Home"; break;
            case "/live": name = "Live server"; break;
            case "/activity": name = "Activity"; break;
            case "/libraries": name = "Libraries"; break;
            case "/users": name = "Users"; break;
            case "/statistics": name = "Statistics"; break;
            case "/seerr": name = "Seerr requests"; break;
            case "/discord": name = "Discord"; break;
            case "/broadcast": name = "Broadcast"; break;
            case "/settings": name = "Settings"; break;
            case "/docs": name = "Help"; break;
            case "/about": name = "About"; break;
            case "/setup": name = "Set up Marquee"; break;
            default:
                name = p.startsWith("/item/") ? "Title" : p.startsWith("/user/") ? "User" : p.startsWith("/library/") ? "Library"
                        : p.startsWith("/ip/") ? "Address" : fixedTitle;
        }
        titleView.setText(name != null ? name : "Marquee");
    }

    /** The Marquee server's own address (its pages never open here). */
    private boolean isServer(Uri u) {
        Uri base = Uri.parse(Prefs.baseUrl(this));
        return u != null && base.getHost() != null && base.getHost().equalsIgnoreCase(u.getHost()) && base.getPort() == u.getPort();
    }

    /** The console wants Marquee's password: the app's own sign-in screen, once. */
    private void askSignIn() {
        if (signInAsked || isFinishing()) {
            return;
        }
        signInAsked = true;
        Hub.get(this).needsSignIn = true;
        startActivityForResult(new Intent(this, SignInActivity.class), SIGN_IN);
    }

    @Override
    public void signedOut() {
        askSignIn();
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == FILE_CHOOSER && fileCallback != null) {
            fileCallback.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
            fileCallback = null;
        } else if (request == SIGN_IN) {
            signInAsked = false;
            if (result == RESULT_OK) {
                reload(); // signed in: the page again, with its data
            } else {
                finish(); // closed without signing in: back to the app
            }
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (console != null) {
            console.setListener(this);
            console.admit();
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        Uri u = Uri.parse(currentUrl);
        if (console != null && console.owns(u) && u.getPath() != null && !u.getPath().equals(MESSAGE)) {
            String q = u.getEncodedQuery();
            out.putString(EXTRA_PATH, u.getEncodedPath() + (q != null ? "?" + q : ""));
        } else {
            out.putString(EXTRA_PATH, startPath);
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onDestroy() {
        if (console != null) {
            console.clearListener(this);
        }
        super.onDestroy();
    }

    private void back() {
        if (web.canGoBack()) {
            web.goBack();
        } else {
            finish();
        }
    }

    /** Back steps back inside the console while it can, then closes the page. */
    private void updateBack() {
        if (Build.VERSION.SDK_INT < 33) {
            return;
        }
        boolean want = web.canGoBack();
        if (want == backRegistered) {
            return;
        }
        if (backCallback == null) {
            backCallback = (android.window.OnBackInvokedCallback) () -> {
                if (web.canGoBack()) {
                    web.goBack();
                }
            };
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
        back();
    }

    /** A plain page of the app's own (never the server's): what went wrong and a way to try again. */
    private void showProblem(String title, String bodyHtml) {
        line.show(false);
        String html = "<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
                + "<style>html,body{height:100%;margin:0;background:#0B0C0F;color:#ECEEF2;font:15px/1.5 system-ui,Roboto,sans-serif}"
                + ".b{min-height:100%;display:flex;flex-direction:column;justify-content:center;padding:32px 24px;box-sizing:border-box;max-width:440px;margin:0 auto}"
                + "h1{font-size:22px;font-weight:600;margin:0 0 8px}p{color:#A3A8B4;margin:0 0 6px}code{color:#ECEEF2;word-break:break-all}"
                + "button{display:block;width:100%;height:46px;border-radius:8px;font:600 15px system-ui,sans-serif;margin-top:24px;border:0;background:#ECEEF2;color:#0B0C0F}</style></head>"
                + "<body><div class='b'><h1>" + escape(title) + "</h1><p>" + bodyHtml + "</p>"
                + "<button onclick='window.MarqueeApp&&MarqueeApp.retry()'>Try again</button></div></body></html>";
        String at = console != null ? console.origin() + MESSAGE : "about:blank";
        currentUrl = at;
        web.loadDataWithBaseURL(at, html, "text/html", "utf-8", null);
    }

    private static String escape(String s) {
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("'", "&#39;").replace("\"", "&quot;");
    }

    private static String jsString(String s) {
        return "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }

    /** What the console's pages may ask of the app. Refused for any other page. */
    final class Bridge {
        private boolean fromMarquee() {
            return console != null && console.owns(Uri.parse(currentUrl));
        }

        @JavascriptInterface
        public void openSetup() {
            if (fromMarquee()) {
                runOnUiThread(() -> startActivity(new Intent(WebActivity.this, SetupActivity.class)));
            }
        }

        @JavascriptInterface
        public void refreshWidgets() {
            if (fromMarquee()) {
                Widgets.refreshAll(WebActivity.this);
            }
        }

        @JavascriptInterface
        public void signIn() {
            if (fromMarquee()) {
                runOnUiThread(WebActivity.this::askSignIn);
            }
        }

        @JavascriptInterface
        public void retry() {
            if (fromMarquee()) {
                runOnUiThread(WebActivity.this::start);
            }
        }

        @JavascriptInterface
        public String version() {
            return BuildInfo.VERSION;
        }
    }
}
