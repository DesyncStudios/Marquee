package app.marquee;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapShader;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;
import android.net.Uri;
import android.webkit.CookieManager;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.json.JSONTokener;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Marquee's web API. Requests carry the app's sign-in (the session cookie the
 * web view and the sign-in screen share) and the widget key, if one is set.
 * Errors come back as ApiException with Marquee's own words ("Incorrect password").
 */
public final class Api {
    public static final class ApiException extends IOException {
        public final int code;

        ApiException(int code, String message) {
            super(message);
            this.code = code;
        }
    }

    // Jellyfin image paths, fetched through Marquee (/api/jfimg/...) so they load
    // even when Jellyfin itself is only reachable from the PC or server it runs on.
    private static final Pattern IMAGE_PATH = Pattern.compile("^/(Items/[A-Za-z0-9-]+/Images/[A-Za-z]+(/\\d+)?|Users/[A-Za-z0-9-]+/Images/Primary)$");
    private static volatile boolean proxyMissing = false;

    private Api() {
    }

    static HttpURLConnection open(Context c, String fullUrl, String method, boolean auth) throws IOException {
        HttpURLConnection conn = (HttpURLConnection) new URL(fullUrl).openConnection();
        conn.setRequestMethod(method);
        conn.setConnectTimeout(6000);
        conn.setReadTimeout(15000);
        conn.setRequestProperty("Accept", "application/json");
        conn.setRequestProperty("User-Agent", "MarqueeAndroid/" + BuildInfo.VERSION);
        if (auth) {
            String key = Prefs.key(c);
            if (!key.isEmpty()) {
                conn.setRequestProperty("x-api-token", key);
            }
            String cookie = cookie(c);
            if (cookie != null && !cookie.isEmpty()) {
                conn.setRequestProperty("Cookie", cookie);
            }
        }
        return conn;
    }

    /** The app's Marquee sign-in (its session cookie), for this app's own requests only. */
    static String cookie(Context c) {
        try {
            return CookieManager.getInstance().getCookie(Prefs.baseUrl(c));
        } catch (Exception e) {
            return null; // no web view on this device: the key alone has to do
        }
    }

    private static String readBody(HttpURLConnection conn) throws IOException {
        int code = conn.getResponseCode();
        InputStream in = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
        String body = in == null ? "" : new String(readAll(in), StandardCharsets.UTF_8);
        if (code >= 400) {
            String detail = null;
            try {
                Object d = new JSONObject(body).opt("detail");
                if (d instanceof String) {
                    detail = (String) d;
                }
            } catch (JSONException ignored) {
                // not JSON
            }
            if (code == 401) {
                throw new ApiException(401, detail != null ? detail : "Sign in needed");
            }
            throw new ApiException(code, detail != null ? detail : "Marquee answered with error " + code);
        }
        return body;
    }

    private static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[16384];
        int n;
        while ((n = in.read(buf)) != -1) {
            out.write(buf, 0, n);
        }
        in.close();
        return out.toByteArray();
    }

    private static Object parse(String body) throws IOException {
        if (body == null || body.trim().isEmpty()) {
            return new JSONObject();
        }
        try {
            return new JSONTokener(body).nextValue();
        } catch (JSONException e) {
            throw new IOException("Marquee sent something unexpected", e);
        }
    }

    private static Object call(Context c, String method, String path, JSONObject body) throws IOException {
        HttpURLConnection conn = open(c, Prefs.baseUrl(c) + path, method, true);
        try {
            if (body != null) {
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json");
                OutputStream out = conn.getOutputStream();
                out.write(body.toString().getBytes(StandardCharsets.UTF_8));
                out.close();
            }
            return parse(readBody(conn));
        } finally {
            conn.disconnect();
        }
    }

    public static JSONObject get(Context c, String path) throws IOException {
        Object o = call(c, "GET", path, null);
        return o instanceof JSONObject ? (JSONObject) o : new JSONObject();
    }

    public static JSONArray getArray(Context c, String path) throws IOException {
        Object o = call(c, "GET", path, null);
        return o instanceof JSONArray ? (JSONArray) o : new JSONArray();
    }

    public static void post(Context c, String path) throws IOException {
        call(c, "POST", path, new JSONObject());
    }

    public static JSONObject post(Context c, String path, JSONObject body) throws IOException {
        Object o = call(c, "POST", path, body == null ? new JSONObject() : body);
        return o instanceof JSONObject ? (JSONObject) o : new JSONObject();
    }

    public static JSONObject put(Context c, String path, JSONObject body) throws IOException {
        Object o = call(c, "PUT", path, body);
        return o instanceof JSONObject ? (JSONObject) o : new JSONObject();
    }

    /** Signs in with Marquee's password; the session cookie goes where the web view and widgets find it. */
    public static void login(Context c, String password) throws IOException {
        String base = Prefs.baseUrl(c);
        HttpURLConnection conn = open(c, base + "/api/auth/login", "POST", false);
        try {
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json");
            OutputStream out = conn.getOutputStream();
            out.write(new JSONObject().put("password", password).toString().getBytes(StandardCharsets.UTF_8));
            out.close();
            readBody(conn);
            Map<String, List<String>> headers = conn.getHeaderFields();
            CookieManager cm = CookieManager.getInstance();
            for (Map.Entry<String, List<String>> e : headers.entrySet()) {
                if (e.getKey() != null && e.getKey().equalsIgnoreCase("Set-Cookie")) {
                    for (String v : e.getValue()) {
                        cm.setCookie(base, v);
                    }
                }
            }
            cm.flush();
        } catch (JSONException e) {
            throw new IOException(e);
        } finally {
            conn.disconnect();
        }
    }

    public static void logout(Context c) {
        try {
            post(c, "/api/auth/logout");
        } catch (IOException ignored) {
            // signed out locally either way
        }
        CookieManager.getInstance().removeAllCookies(null);
        CookieManager.getInstance().flush();
    }

    /** The live feed: /api/live/stream as server-sent events. The caller reads and disconnects. */
    static HttpURLConnection stream(Context c, String path) throws IOException {
        HttpURLConnection conn = open(c, Prefs.baseUrl(c) + path, "GET", true);
        conn.setRequestProperty("Accept", "text/event-stream");
        conn.setReadTimeout(45000); // the server sends a keep-alive every 20 s
        return conn;
    }

    /** Why an address won't do on Connect: what to say, and whether "check the address…" belongs after it. */
    static final class Check {
        final String reason;
        final boolean addHint;

        Check(String reason, boolean addHint) {
            this.reason = reason;
            this.addHint = addHint;
        }
    }

    /** Is there a Marquee at this address? Returns null if so, else why not (for the Connect screen). */
    static Check check(Context c, String baseUrl) {
        HttpURLConnection conn = null;
        try {
            conn = open(c, baseUrl + "/api/healthz", "GET", false);
            int code = conn.getResponseCode();
            String body = code == 200 ? new String(readAll(conn.getInputStream()), StandardCharsets.UTF_8) : "";
            if (code == 200 && body.contains("\"bot_ready\"")) {
                return null;
            }
        } catch (IOException e) {
            return new Check("Nothing answered at " + baseUrl + ".", true);
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
        // something answered, but not Marquee: often the Jellyfin address, typed by mistake
        if (ServerProbe.jellyfinAt(baseUrl, "MarqueeAndroid/" + BuildInfo.VERSION)) {
            return new Check(ServerProbe.NOT_MARQUEE, false);
        }
        return new Check(baseUrl + " answered, but it isn't Marquee (or it's an old version).", true);
    }

    /** The console API this app's copy of the console needs (/api/identity's "api"). */
    static final int API_NEEDED = 1;

    /**
     * What /api/identity says about the Marquee at this address (it needs no sign-in), or
     * null when nothing there answers as Marquee's identity (an older Marquee, or not Marquee).
     * Throws when nothing answers at all.
     */
    static JSONObject identity(Context c, String baseUrl) throws IOException {
        HttpURLConnection conn = open(c, baseUrl + "/api/identity", "GET", false);
        try {
            if (conn.getResponseCode() != 200) {
                return null;
            }
            JSONObject o = new JSONObject(new String(readAll(conn.getInputStream()), StandardCharsets.UTF_8));
            return "marquee".equals(o.optString("app")) ? o : null;
        } catch (JSONException e) {
            return null;
        } finally {
            conn.disconnect();
        }
    }

    /** Too old for this app's console: no identity, or an "api" below what the app needs. */
    static boolean tooOld(JSONObject identity) {
        return identity == null || identity.optInt("api", 0) < API_NEEDED;
    }

    /** Newer than this app knows: it still connects, and suggests updating the app. */
    static boolean newer(JSONObject identity) {
        return identity != null && identity.optInt("api", 0) > API_NEEDED;
    }

    public static JSONArray array(JSONObject o, String name) {
        JSONArray a = o == null ? null : o.optJSONArray(name);
        return a == null ? new JSONArray() : a;
    }

    // ---------------------------------------------------------------- images
    /** An image's bytes: through Marquee for Jellyfin images, straight from the URL otherwise. */
    static byte[] imageBytes(Context c, String url) {
        if (url == null || url.isEmpty()) {
            return null;
        }
        Uri u = Uri.parse(url);
        String path = u.getPath();
        if (!proxyMissing && path != null && IMAGE_PATH.matcher(path).matches()) {
            String q = u.getEncodedQuery();
            byte[] via = fetch(c, Prefs.baseUrl(c) + "/api/jfimg" + path + (q == null ? "" : "?" + q), true);
            if (via != null) {
                return via;
            }
        }
        if (url.startsWith("/")) {
            url = Prefs.baseUrl(c) + url;
        }
        return fetch(c, url, false);
    }

    private static byte[] fetch(Context c, String url, boolean viaMarquee) {
        HttpURLConnection conn = null;
        try {
            conn = open(c, url, "GET", viaMarquee);
            conn.setRequestProperty("Accept", "image/*");
            conn.setInstanceFollowRedirects(true);
            int code = conn.getResponseCode();
            if (code == 404 && viaMarquee) {
                proxyMissing = true; // an older Marquee without /api/jfimg: go straight to Jellyfin from now on
                return null;
            }
            return code == 200 ? readAll(conn.getInputStream()) : null;
        } catch (Exception e) {
            return null;
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    /** A poster, cropped to 2:3 and with rounded corners, at most maxWidth px wide. Null if it can't load. */
    public static Bitmap poster(Context c, String url, int maxWidth) {
        Bitmap b = Images.get(c, url, maxWidth);
        if (b == null) {
            return null;
        }
        return rounded(cropTo(b, 2f / 3f), Math.max(4, Math.round(b.getWidth() * 0.06f)));
    }

    /** An image at most maxWidth px wide, through the shared cache. */
    public static Bitmap image(Context c, String url, int maxWidth) {
        return Images.get(c, url, maxWidth);
    }

    static Bitmap cropTo(Bitmap b, float ratio) {
        int w = b.getWidth(), h = b.getHeight();
        if (Math.abs(w / (float) h - ratio) < 0.01f) {
            return b;
        }
        int cw = w, ch = h;
        if (w / (float) h > ratio) {
            cw = Math.round(h * ratio);
        } else {
            ch = Math.round(w / ratio);
        }
        return Bitmap.createBitmap(b, (w - cw) / 2, (h - ch) / 4, cw, ch);
    }

    static Bitmap rounded(Bitmap src, int radius) {
        Bitmap out = Bitmap.createBitmap(src.getWidth(), src.getHeight(), Bitmap.Config.ARGB_8888);
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setShader(new BitmapShader(src, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP));
        new Canvas(out).drawRoundRect(new RectF(0, 0, src.getWidth(), src.getHeight()), radius, radius, p);
        return out;
    }
}
