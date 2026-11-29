package app.marquee;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * When the address typed on Connect isn't Marquee: is it the Jellyfin server instead?
 * People often type their Jellyfin address there. Plain Java (no Android classes),
 * so tests/ServerProbeTest.java runs it against a fake Jellyfin on any JDK.
 */
final class ServerProbe {
    private static final Pattern PRODUCT = Pattern.compile("\"ProductName\"\\s*:\\s*\"([^\"]*)\"");

    /** What Connect says when the address is the Jellyfin server rather than Marquee. */
    static final String NOT_MARQUEE = "That's your Jellyfin server, not Marquee. Use the address Marquee shows in "
            + "Settings → Remote access (at home: the address of the computer Marquee runs on, with :8099).";

    private ServerProbe() {
    }

    /**
     * Does a Jellyfin server answer at this address? Asks its /System/Info/Public (which
     * needs no sign-in); when a path was typed (https://example.org/stats), the bare
     * origin is asked too.
     */
    static boolean jellyfinAt(String baseUrl, String userAgent) {
        String base = trimSlash(baseUrl);
        if (ask(base, userAgent)) {
            return true;
        }
        String origin = origin(base);
        return origin != null && !origin.equals(base) && ask(origin, userAgent);
    }

    /** Is this /System/Info/Public answer Jellyfin's (its ProductName is "Jellyfin Server")? */
    static boolean isJellyfin(String body) {
        if (body == null) {
            return false;
        }
        Matcher m = PRODUCT.matcher(body);
        return m.find() && m.group(1).toLowerCase(Locale.ROOT).contains("jellyfin");
    }

    private static boolean ask(String base, String userAgent) {
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(base + "/System/Info/Public").openConnection();
            c.setConnectTimeout(5000);
            c.setReadTimeout(8000);
            c.setInstanceFollowRedirects(true);
            c.setRequestProperty("Accept", "application/json");
            if (userAgent != null) {
                c.setRequestProperty("User-Agent", userAgent);
            }
            if (c.getResponseCode() != 200) {
                return false;
            }
            try (InputStream in = c.getInputStream()) {
                return isJellyfin(read(in, 64 * 1024));
            }
        } catch (IOException | RuntimeException e) {
            return false;
        } finally {
            if (c != null) {
                c.disconnect();
            }
        }
    }

    /** https://example.org/stats → https://example.org; null when there's nothing to strip. */
    static String origin(String base) {
        int scheme = base.indexOf("://");
        if (scheme < 0) {
            return null;
        }
        int slash = base.indexOf('/', scheme + 3);
        return slash < 0 ? null : base.substring(0, slash);
    }

    private static String trimSlash(String s) {
        String t = s == null ? "" : s.trim();
        while (t.endsWith("/")) {
            t = t.substring(0, t.length() - 1);
        }
        return t;
    }

    private static String read(InputStream in, int max) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) != -1 && b.size() < max) {
            b.write(buf, 0, n);
        }
        return new String(b.toByteArray(), StandardCharsets.UTF_8);
    }
}
