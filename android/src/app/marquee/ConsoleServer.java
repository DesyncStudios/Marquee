package app.marquee;

import android.content.Context;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.util.Base64;
import android.webkit.CookieManager;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * The console in the app, from the app's own copy. The app never shows a page a
 * Marquee server serves: this loopback server answers the web view with the
 * console's files bundled in the APK (assets/console, copied from app/web/static
 * when the app is built, so they match the app's version) and passes the
 * console's /api/* requests on to the Marquee the app is connected to, with the
 * app's own sign-in (its session cookie, and its API key when one is set) and
 * the MarqueeAndroid/ user agent. The sign-in never reaches the page.
 *
 * The console's log-in, setup and sign-out paths are the app's: /login goes to
 * the app's sign-in screen, /setup is the bundled setup page, and
 * POST /api/auth/logout signs the app out.
 *
 * Only the app's web view gets in: every request must carry a per-run secret
 * cookie that only the web view is given, the Host must be this origin, and a
 * cross-site Origin is refused. So another app on the phone can't borrow the
 * app's sign-in through it. The same design as the Windows app's console proxy.
 */
final class ConsoleServer {
    interface Listener {
        /** Sign out in the console: the app has signed out (called on the main thread). */
        void signedOut();
    }

    static final String COOKIE = "mq_app";
    private static final String ASSETS = "console/";
    // The console's pages (kept in step with app/main.py and MX_PATHS in mix.js).
    private static final Set<String> PAGES = new HashSet<>(Arrays.asList("/", "/live", "/activity", "/libraries",
            "/users", "/statistics", "/seerr", "/discord", "/broadcast", "/settings", "/docs", "/about"));
    private static final String[] DETAIL = {"/item/", "/user/", "/library/", "/ip/"};
    // Not passed on to the server: hop-by-hop headers, and the page's own cookie, sign-in, origin and host.
    private static final Set<String> DROP_REQUEST = new HashSet<>(Arrays.asList("connection", "keep-alive",
            "proxy-authenticate", "proxy-authorization", "proxy-connection", "te", "trailer", "trailers",
            "transfer-encoding", "upgrade", "host", "cookie", "authorization", "x-api-token", "origin", "referer",
            "user-agent", "content-length", "expect"));
    // Not passed back to the page: hop-by-hop headers, the server's cookies (kept by the app) and the phone's own notes.
    private static final Set<String> DROP_RESPONSE = new HashSet<>(Arrays.asList("connection", "keep-alive",
            "transfer-encoding", "set-cookie", "trailer", "upgrade", "proxy-connection"));
    private static final String LOGIN_PAGE = "<!doctype html><html><head><meta charset='utf-8'>"
            + "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            + "<style>html,body{margin:0;height:100%;background:#0B0C0F}</style></head><body>"
            + "<script>try{window.MarqueeApp&&MarqueeApp.signIn()}catch(e){}</script></body></html>";

    private static ConsoleServer instance;

    private final Context app;
    private final String secret;
    private final ServerSocket socket;
    private final ExecutorService pool;
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile Listener listener;

    static synchronized ConsoleServer get(Context c) throws IOException {
        if (instance == null || instance.socket.isClosed()) {
            instance = new ConsoleServer(c.getApplicationContext());
        }
        return instance;
    }

    private ConsoleServer(Context app) throws IOException {
        this.app = app;
        byte[] b = new byte[32];
        new SecureRandom().nextBytes(b);
        secret = Base64.encodeToString(b, Base64.URL_SAFE | Base64.NO_PADDING | Base64.NO_WRAP);
        // the same port as last time when it's free, so the console's saved choices (its local storage) carry over
        android.content.SharedPreferences sp = app.getSharedPreferences("console", Context.MODE_PRIVATE);
        InetAddress lo = InetAddress.getByName("127.0.0.1");
        ServerSocket s = null;
        int last = sp.getInt("port", 0);
        if (last > 1024) {
            try {
                s = new ServerSocket(last, 50, lo);
            } catch (IOException taken) {
                s = null;
            }
        }
        socket = s != null ? s : new ServerSocket(0, 50, lo);
        sp.edit().putInt("port", socket.getLocalPort()).apply();
        pool = Executors.newCachedThreadPool(r -> {
            Thread t = new Thread(r, "marquee-console");
            t.setDaemon(true);
            return t;
        });
        Thread accept = new Thread(this::acceptLoop, "marquee-console-accept");
        accept.setDaemon(true);
        accept.start();
    }

    int port() {
        return socket.getLocalPort();
    }

    String origin() {
        return "http://127.0.0.1:" + port();
    }

    /** Is this address one of the app's own console pages? */
    boolean owns(Uri u) {
        return u != null && "http".equals(u.getScheme()) && "127.0.0.1".equals(u.getHost()) && u.getPort() == port();
    }

    /** Where the web view opens a console page ("/" for anything that isn't one). */
    String url(String path) {
        return origin() + (path != null && path.startsWith("/") && !path.startsWith("//") ? path : "/");
    }

    /** Gives the web view (and only it) this run's key to the console. Not written to disk. */
    void admit() {
        CookieManager.getInstance().setCookie(origin(), COOKIE + "=" + secret + "; Path=/; HttpOnly; SameSite=Strict");
    }

    void setListener(Listener l) {
        listener = l;
    }

    void clearListener(Listener l) {
        if (listener == l) {
            listener = null;
        }
    }

    // ------------------------------------------------------------------ serving
    private void acceptLoop() {
        while (!socket.isClosed()) {
            try {
                final Socket s = socket.accept();
                pool.execute(() -> handle(s));
            } catch (IOException e) {
                if (socket.isClosed()) {
                    return;
                }
            }
        }
    }

    private static final class Req {
        String method, path, query;
        final Map<String, String> headers = new LinkedHashMap<>(); // lower-case names
    }

    private void handle(Socket s) {
        try (Socket sock = s) {
            sock.setSoTimeout(30000);
            InputStream in = new BufferedInputStream(sock.getInputStream());
            OutputStream out = new BufferedOutputStream(sock.getOutputStream(), 16384);
            Req r = readHead(in);
            if (r == null) {
                return;
            }
            if (!allowed(r)) {
                text(out, 403, "Open Marquee from its app.");
                return;
            }
            route(r, in, out, sock);
            out.flush();
        } catch (Exception ignored) {
            // the page went away mid-answer, or sent something that isn't HTTP
        }
    }

    /** Only the app's web view: this origin's Host, no cross-site Origin, the secret cookie. */
    private boolean allowed(Req r) {
        String host = r.headers.get("host");
        if (host == null || !host.equals("127.0.0.1:" + port())) {
            return false;
        }
        String o = r.headers.get("origin");
        if (o != null && !o.equals(origin())) {
            return false;
        }
        String key = cookieValue(r.headers.get("cookie"), COOKIE);
        return key != null && MessageDigest.isEqual(key.getBytes(StandardCharsets.UTF_8), secret.getBytes(StandardCharsets.UTF_8));
    }

    private void route(Req r, InputStream in, OutputStream out, Socket sock) throws IOException {
        String p = r.path;
        boolean read = r.method.equals("GET") || r.method.equals("HEAD");
        if (read && (PAGES.contains(p) || detail(p))) {
            asset(out, r, "index.html");
        } else if (read && p.equals("/setup")) {
            asset(out, r, "setup.html");
        } else if (read && p.equals("/login")) {
            // the web view normally catches /login before it loads (WebActivity); this answers if it doesn't
            send(out, r, 200, "text/html; charset=utf-8", LOGIN_PAGE.getBytes(StandardCharsets.UTF_8));
        } else if (read && p.equals("/favicon.ico")) {
            asset(out, r, "img/favicon.ico");
        } else if (read && p.equals("/sw.js")) {
            asset(out, r, "sw.js"); // old copies of the console installed a service worker; this one removes itself
        } else if (read && p.startsWith("/static/")) {
            asset(out, r, p.substring("/static/".length()));
        } else if (p.equals("/api/auth/logout") && r.method.equals("POST")) {
            drain(body(r, in));
            signOut();
            send(out, r, 200, "application/json", "{\"ok\":true}".getBytes(StandardCharsets.UTF_8));
        } else if (p.startsWith("/api/auth/desktop")) {
            json(out, 404, "Not here", "not_here");
        } else if (p.startsWith("/api/")) {
            proxy(r, in, out);
        } else {
            text(out, 404, "Not found");
        }
    }

    private static boolean detail(String p) {
        for (String d : DETAIL) {
            if (p.startsWith(d) && p.length() > d.length()) {
                return true;
            }
        }
        return false;
    }

    /** Sign out in the console signs the app out, as More → Sign out does. */
    private void signOut() {
        Api.logout(app); // tells Marquee (the session ends there too), then forgets it here
        main.post(() -> {
            Hub.get(app).clear();
            Widgets.refreshAll(app);
            Listener l = listener;
            if (l != null) {
                l.signedOut();
            }
        });
    }

    // ------------------------------------------------------------------ the console's own files
    private void asset(OutputStream out, Req r, String name) throws IOException {
        if (name.isEmpty() || name.startsWith("/") || name.contains("..") || name.contains("\\")) {
            text(out, 404, "Not found");
            return;
        }
        byte[] data;
        try (InputStream a = app.getAssets().open(ASSETS + name)) {
            data = readAll(a);
        } catch (IOException e) {
            text(out, 404, "Not found");
            return;
        }
        send(out, r, 200, mime(name), data);
    }

    private static String mime(String name) {
        String n = name.toLowerCase(Locale.ROOT);
        if (n.endsWith(".html")) return "text/html; charset=utf-8";
        if (n.endsWith(".js")) return "text/javascript; charset=utf-8";
        if (n.endsWith(".css")) return "text/css; charset=utf-8";
        if (n.endsWith(".svg")) return "image/svg+xml";
        if (n.endsWith(".png")) return "image/png";
        if (n.endsWith(".ico")) return "image/x-icon";
        if (n.endsWith(".woff2")) return "font/woff2";
        if (n.endsWith(".json")) return "application/json";
        if (n.endsWith(".webmanifest")) return "application/manifest+json";
        if (n.endsWith(".txt")) return "text/plain; charset=utf-8";
        return "application/octet-stream";
    }

    // ------------------------------------------------------------------ /api: on to Marquee
    private void proxy(Req r, InputStream in, OutputStream out) throws IOException {
        if (!Prefs.configured(app)) {
            drain(body(r, in));
            json(out, 503, "Marquee isn't connected.", "not_connected");
            return;
        }
        String base = Prefs.baseUrl(app);
        String accept = r.headers.get("accept");
        boolean stream = accept != null && accept.contains("text/event-stream");
        HttpURLConnection c = null;
        boolean answered = false;
        try {
            c = (HttpURLConnection) new URL(base + r.path + (r.query != null ? "?" + r.query : "")).openConnection();
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            c.setConnectTimeout(10000);
            c.setReadTimeout(stream ? 0 : 120000); // the live feed stays open; the server sends a keep-alive
            c.setRequestMethod(r.method);
            for (Map.Entry<String, String> h : r.headers.entrySet()) {
                if (!DROP_REQUEST.contains(h.getKey())) {
                    c.setRequestProperty(h.getKey(), h.getValue());
                }
            }
            if (stream) {
                c.setRequestProperty("Accept-Encoding", "identity"); // each event as it comes
            }
            String ua = r.headers.get("user-agent");
            ua = ua == null ? "" : ua;
            c.setRequestProperty("User-Agent", ua.contains("MarqueeAndroid/") ? ua : (ua + " MarqueeAndroid/" + BuildInfo.VERSION).trim());
            String key = Prefs.key(app);
            if (!key.isEmpty()) {
                c.setRequestProperty("x-api-token", key);
            }
            String cookie = Api.cookie(app);
            if (cookie != null && !cookie.isEmpty()) {
                c.setRequestProperty("Cookie", cookie);
            }
            boolean hasBody = length(r) > 0 || chunked(r);
            boolean needsBody = r.method.equals("POST") || r.method.equals("PUT");
            if (hasBody || needsBody) {
                long len = length(r);
                c.setDoOutput(true);
                if (len >= 0 || !hasBody) {
                    c.setFixedLengthStreamingMode(Math.max(0, len));
                } else {
                    c.setChunkedStreamingMode(16384);
                }
                try (OutputStream up = c.getOutputStream()) {
                    copy(body(r, in), up, false);
                }
            }
            int code = c.getResponseCode();
            StringBuilder head = new StringBuilder("HTTP/1.1 ").append(code).append(' ').append(reason(code)).append("\r\n");
            for (Map.Entry<String, List<String>> h : c.getHeaderFields().entrySet()) {
                String k = h.getKey();
                if (k == null) {
                    continue; // the status line
                }
                String lk = k.toLowerCase(Locale.ROOT);
                if (lk.equals("set-cookie")) {
                    // a new sign-in from Marquee (a changed password, say): the app keeps it, the page never sees it
                    for (String v : h.getValue()) {
                        CookieManager.getInstance().setCookie(base, v);
                    }
                    continue;
                }
                if (DROP_RESPONSE.contains(lk) || lk.startsWith("x-android-")) {
                    continue;
                }
                for (String v : h.getValue()) {
                    head.append(k).append(": ").append(lk.equals("location") ? relative(v, base) : v).append("\r\n");
                }
            }
            head.append("Connection: close\r\n\r\n");
            answered = true;
            out.write(head.toString().getBytes(StandardCharsets.ISO_8859_1));
            out.flush();
            if (!r.method.equals("HEAD") && code != 204 && code != 304) {
                InputStream body = code >= 400 ? c.getErrorStream() : c.getInputStream();
                if (body != null) {
                    try (InputStream b = body) {
                        copy(b, out, true);
                    }
                }
            }
        } catch (IOException e) {
            if (answered) {
                throw e; // the page or Marquee went away mid-answer: just close
            }
            json(out, 502, "Marquee isn't answering right now.", "unreachable");
        } finally {
            if (c != null) {
                c.disconnect();
            }
        }
    }

    /** A redirect to the server itself stays in the app (made relative); anything else is left alone. */
    private static String relative(String location, String base) {
        Uri u = Uri.parse(location), t = Uri.parse(base);
        if (u.getScheme() != null && u.getHost() != null && u.getHost().equalsIgnoreCase(t.getHost()) && u.getPort() == t.getPort()) {
            String p = u.getEncodedPath();
            return (p == null || p.isEmpty() ? "/" : p) + (u.getEncodedQuery() != null ? "?" + u.getEncodedQuery() : "");
        }
        return location;
    }

    // ------------------------------------------------------------------ HTTP, the small parts
    private static Req readHead(InputStream in) throws IOException {
        int[] budget = {65536};
        String line = readLine(in, budget);
        if (line == null || line.isEmpty()) {
            return null;
        }
        String[] parts = line.split(" ");
        if (parts.length < 3 || !parts[1].startsWith("/")) {
            return null;
        }
        Req r = new Req();
        r.method = parts[0].toUpperCase(Locale.ROOT);
        int q = parts[1].indexOf('?');
        r.path = q >= 0 ? parts[1].substring(0, q) : parts[1];
        r.query = q >= 0 ? parts[1].substring(q + 1) : null;
        String h;
        while ((h = readLine(in, budget)) != null && !h.isEmpty()) {
            int colon = h.indexOf(':');
            if (colon <= 0) {
                continue;
            }
            String name = h.substring(0, colon).trim().toLowerCase(Locale.ROOT);
            String value = h.substring(colon + 1).trim();
            String had = r.headers.get(name);
            r.headers.put(name, had == null ? value : had + (name.equals("cookie") ? "; " : ", ") + value);
        }
        return r;
    }

    private static String readLine(InputStream in, int[] budget) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream(128);
        int ch;
        while ((ch = in.read()) != -1) {
            if (--budget[0] < 0) {
                throw new IOException("request head too large");
            }
            if (ch == '\n') {
                break;
            }
            if (ch != '\r') {
                b.write(ch);
            }
        }
        if (ch == -1 && b.size() == 0) {
            return null;
        }
        return new String(b.toByteArray(), StandardCharsets.ISO_8859_1);
    }

    private static boolean chunked(Req r) {
        String te = r.headers.get("transfer-encoding");
        return te != null && te.toLowerCase(Locale.ROOT).contains("chunked");
    }

    private static long length(Req r) {
        if (chunked(r)) {
            return -1;
        }
        try {
            String v = r.headers.get("content-length");
            return v == null ? -1 : Long.parseLong(v.trim());
        } catch (NumberFormatException e) {
            return -1;
        }
    }

    /** The request's body, however the page sent it (none, a length, or chunks). */
    private static InputStream body(Req r, InputStream in) {
        if (chunked(r)) {
            return new Chunked(in);
        }
        return new Bounded(in, Math.max(0, length(r)));
    }

    private static void drain(InputStream body) throws IOException {
        byte[] buf = new byte[8192];
        while (body.read(buf) != -1) {
            // discard
        }
    }

    private static void copy(InputStream from, OutputStream to, boolean flushEach) throws IOException {
        byte[] buf = new byte[16384];
        int n;
        while ((n = from.read(buf)) != -1) {
            to.write(buf, 0, n);
            if (flushEach) {
                to.flush(); // the live feed: every event as it arrives
            }
        }
        to.flush();
    }

    private static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        byte[] buf = new byte[16384];
        int n;
        while ((n = in.read(buf)) != -1) {
            b.write(buf, 0, n);
        }
        return b.toByteArray();
    }

    private static String cookieValue(String header, String name) {
        if (header == null) {
            return null;
        }
        for (String part : header.split(";")) {
            String p = part.trim();
            if (p.startsWith(name + "=")) {
                return p.substring(name.length() + 1);
            }
        }
        return null;
    }

    private static void send(OutputStream out, Req r, int code, String type, byte[] body) throws IOException {
        String head = "HTTP/1.1 " + code + " " + reason(code) + "\r\n"
                + "Content-Type: " + type + "\r\n"
                + "Content-Length: " + body.length + "\r\n"
                + "Cache-Control: no-store\r\n"
                + "X-Content-Type-Options: nosniff\r\n"
                + "Referrer-Policy: no-referrer\r\n"
                + "Connection: close\r\n\r\n";
        out.write(head.getBytes(StandardCharsets.ISO_8859_1));
        if (r == null || !r.method.equals("HEAD")) {
            out.write(body);
        }
        out.flush();
    }

    private static void text(OutputStream out, int code, String msg) throws IOException {
        send(out, null, code, "text/plain; charset=utf-8", msg.getBytes(StandardCharsets.UTF_8));
    }

    private static void json(OutputStream out, int code, String detail, String why) throws IOException {
        String body = "{\"detail\":\"" + detail.replace("\"", "\\\"") + "\",\"code\":\"" + why + "\"}";
        send(out, null, code, "application/json", body.getBytes(StandardCharsets.UTF_8));
    }

    private static String reason(int code) {
        switch (code) {
            case 200: return "OK";
            case 201: return "Created";
            case 204: return "No Content";
            case 301: return "Moved Permanently";
            case 302: return "Found";
            case 304: return "Not Modified";
            case 400: return "Bad Request";
            case 401: return "Unauthorized";
            case 403: return "Forbidden";
            case 404: return "Not Found";
            case 409: return "Conflict";
            case 422: return "Unprocessable Content";
            case 429: return "Too Many Requests";
            case 500: return "Internal Server Error";
            case 502: return "Bad Gateway";
            case 503: return "Service Unavailable";
            default: return "Status";
        }
    }

    /** A body with a known length: reads exactly that much and no further. */
    private static final class Bounded extends InputStream {
        private final InputStream in;
        private long left;

        Bounded(InputStream in, long length) {
            this.in = in;
            this.left = length;
        }

        @Override
        public int read() throws IOException {
            byte[] one = new byte[1];
            return read(one, 0, 1) == -1 ? -1 : one[0] & 0xff;
        }

        @Override
        public int read(byte[] b, int off, int len) throws IOException {
            if (left <= 0) {
                return -1;
            }
            int n = in.read(b, off, (int) Math.min(len, left));
            if (n == -1) {
                left = 0;
                return -1;
            }
            left -= n;
            return n;
        }
    }

    /** A chunked body, unwrapped. */
    private static final class Chunked extends InputStream {
        private final InputStream in;
        private long left = 0;
        private boolean done = false;

        Chunked(InputStream in) {
            this.in = in;
        }

        @Override
        public int read() throws IOException {
            byte[] one = new byte[1];
            return read(one, 0, 1) == -1 ? -1 : one[0] & 0xff;
        }

        @Override
        public int read(byte[] b, int off, int len) throws IOException {
            if (done) {
                return -1;
            }
            if (left == 0) {
                String line = readLine(in, new int[]{8192});
                if (line == null) {
                    done = true;
                    return -1;
                }
                int semi = line.indexOf(';');
                try {
                    left = Long.parseLong((semi >= 0 ? line.substring(0, semi) : line).trim(), 16);
                } catch (NumberFormatException e) {
                    throw new IOException("bad chunk");
                }
                if (left == 0) {
                    String t;
                    while ((t = readLine(in, new int[]{8192})) != null && !t.isEmpty()) {
                        // trailers: ignored
                    }
                    done = true;
                    return -1;
                }
            }
            int n = in.read(b, off, (int) Math.min(len, left));
            if (n == -1) {
                done = true;
                return -1;
            }
            left -= n;
            if (left == 0) {
                readLine(in, new int[]{8192}); // the CRLF after each chunk
            }
            return n;
        }
    }
}
