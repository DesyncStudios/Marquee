package app.marquee;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * There's no app store to deliver updates, so the app asks GitHub itself: at
 * most once a day it reads the latest release of {@link BuildInfo#UPDATE_REPO}
 * and remembers a newer Marquee-Android-<version>.apk if there is one. Nothing
 * is downloaded or installed without the person tapping it.
 */
final class Updates {
    static final class Release {
        final String version, url;

        Release(String version, String url) {
            this.version = version;
            this.url = url;
        }
    }

    private static final Pattern APK = Pattern.compile("^Marquee-Android-(\\d+(?:\\.\\d+)*)\\.apk$");
    private static final long DAY = 24L * 60 * 60 * 1000;

    private Updates() {
    }

    private static SharedPreferences sp(Context c) {
        return c.getSharedPreferences("updates", Context.MODE_PRIVATE);
    }

    /** A newer release the person hasn't dismissed, from the last check (no network). */
    static Release pending(Context c) {
        SharedPreferences p = sp(c);
        String v = p.getString("version", ""), url = p.getString("url", "");
        if (v.isEmpty() || url.isEmpty() || v.equals(p.getString("dismissed", "")) || compare(v, BuildInfo.VERSION) <= 0) {
            return null;
        }
        return new Release(v, url);
    }

    static void dismiss(Context c, String version) {
        sp(c).edit().putString("dismissed", version).apply();
    }

    /** Ask GitHub if it's been a day. Blocking: call off the main thread. */
    static void checkIfDue(Context c) {
        if (BuildInfo.UPDATE_REPO.isEmpty()) {
            return;
        }
        SharedPreferences p = sp(c);
        long now = System.currentTimeMillis();
        if (now - p.getLong("checked", 0) < DAY) {
            return;
        }
        HttpURLConnection conn = null;
        try {
            conn = (HttpURLConnection) new URL("https://api.github.com/repos/" + BuildInfo.UPDATE_REPO + "/releases/latest").openConnection();
            conn.setConnectTimeout(8000);
            conn.setReadTimeout(12000);
            conn.setRequestProperty("Accept", "application/vnd.github+json");
            conn.setRequestProperty("User-Agent", "MarqueeAndroid/" + BuildInfo.VERSION);
            if (conn.getResponseCode() != 200) {
                p.edit().putLong("checked", now).apply();
                return;
            }
            InputStream in = conn.getInputStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) != -1) {
                out.write(buf, 0, n);
            }
            in.close();
            JSONObject rel = new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
            JSONArray assets = rel.optJSONArray("assets");
            String best = "", url = "";
            for (int i = 0; assets != null && i < assets.length(); i++) {
                JSONObject a = assets.optJSONObject(i);
                Matcher m = a == null ? null : APK.matcher(a.optString("name", ""));
                if (m != null && m.matches() && compare(m.group(1), best) > 0) {
                    best = m.group(1);
                    url = a.optString("browser_download_url", "");
                }
            }
            SharedPreferences.Editor e = p.edit().putLong("checked", now);
            if (!best.isEmpty() && url.startsWith("https://")) {
                e.putString("version", best).putString("url", url);
            }
            e.apply();
        } catch (Exception ignored) {
            // offline, or GitHub is slow: try again next time the app opens
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    /** "5.10" > "5.9"; missing parts count as 0. */
    static int compare(String a, String b) {
        String[] x = a.isEmpty() ? new String[0] : a.split("\\."), y = b.isEmpty() ? new String[0] : b.split("\\.");
        for (int i = 0; i < Math.max(x.length, y.length); i++) {
            int p = i < x.length ? parse(x[i]) : 0, q = i < y.length ? parse(y[i]) : 0;
            if (p != q) {
                return p < q ? -1 : 1;
            }
        }
        return 0;
    }

    private static int parse(String s) {
        try {
            return Integer.parseInt(s.replaceAll("\\D", ""));
        } catch (NumberFormatException e) {
            return 0;
        }
    }
}
