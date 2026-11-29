package app.marquee;

import android.content.Context;
import android.content.SharedPreferences;

/** Where Marquee is, and the optional widget key. Nothing is set until the first-run screen. */
public final class Prefs {
    private static final String FILE = "marquee";

    private Prefs() {
    }

    private static SharedPreferences sp(Context c) {
        return c.getSharedPreferences(FILE, Context.MODE_PRIVATE);
    }

    /** "192.168.1.50:8099/" -> "http://192.168.1.50:8099"; "" stays "". */
    public static String normalize(String raw) {
        String s = raw == null ? "" : raw.trim();
        if (s.isEmpty()) {
            return "";
        }
        if (!s.startsWith("http://") && !s.startsWith("https://")) {
            s = "http://" + s;
        }
        while (s.endsWith("/")) {
            s = s.substring(0, s.length() - 1);
        }
        return s;
    }

    public static String baseUrl(Context c) {
        return normalize(sp(c).getString("base_url", ""));
    }

    public static boolean configured(Context c) {
        return !baseUrl(c).isEmpty();
    }

    /** An API key from Marquee's Settings -> API keys: lets widgets in without the app's sign-in. */
    public static String key(Context c) {
        String k = sp(c).getString("api_key", "");
        return k == null ? "" : k.trim();
    }

    public static void save(Context c, String url, String key) {
        sp(c).edit().putString("base_url", normalize(url)).putString("api_key", key == null ? "" : key.trim()).apply();
    }
}
