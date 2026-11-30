package app.marquee;

import java.net.URI;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The rules an update has to pass, kept apart from Android so tests/UpdateRulesTest.java
 * runs them on any JDK: which version is newer, which release asset is the app, which
 * addresses a download may come from, and the published SHA-256 to check it against.
 * The same rules as the Windows app's updates.py.
 */
final class UpdateRules {
    // A pre-release comes before its release: 1.1.0.dev1 < 1.1.0a1 < 1.1.0b1 < 1.1.0rc1 < 1.1.0.
    // Both spellings count: "1.1.0b1" and "1.1.0-beta.1".
    private static final String PRE = "(?:[-._]?(dev|alpha|a|beta|b|preview|pre|rc|c)[-._]?(\\d*))?";
    private static final Pattern VERSION = Pattern.compile("^\\s*v?(\\d+(?:\\.\\d+)*)" + PRE, Pattern.CASE_INSENSITIVE);
    /** The app's file in a release: Marquee-Android-<version>.apk. */
    static final Pattern APK = Pattern.compile(
            "^Marquee-Android-(\\d+(?:\\.\\d+)*(?:[-._]?(?:dev|alpha|a|beta|b|preview|pre|rc|c)[-._]?\\d*)?)\\.apk$",
            Pattern.CASE_INSENSITIVE);
    static final String SUMS = "SHA256SUMS.txt";
    private static final int FINAL = 4;

    private UpdateRules() {
    }

    private static int rank(String pre) {
        switch (pre.toLowerCase(Locale.ROOT)) {
            case "dev":
                return 0;
            case "alpha":
            case "a":
                return 1;
            case "beta":
            case "b":
                return 2;
            default:   // preview, pre, rc, c
                return 3;
        }
    }

    /** (numbers…, pre-release rank, pre-release number): a final release ranks last. */
    private static long[] key(String v) {
        Matcher m = VERSION.matcher(v == null ? "" : v);
        List<Long> out = new ArrayList<>();
        int r = FINAL;
        long n = 0;
        if (m.find()) {
            for (String p : m.group(1).split("\\.")) {
                out.add(parse(p));
            }
            if (m.group(2) != null) {
                r = rank(m.group(2));
                n = m.group(3) == null || m.group(3).isEmpty() ? 0 : parse(m.group(3));
            }
        } else {   // not a version we can read: digits only, as before
            for (String p : (v == null ? "" : v).split("\\.")) {
                out.add(parse(p.replaceAll("\\D", "")));
            }
        }
        long[] k = new long[out.size() + 2];
        for (int i = 0; i < out.size(); i++) {
            k[i] = out.get(i);
        }
        k[out.size()] = r;
        k[out.size() + 1] = n;
        return k;
    }

    private static long parse(String s) {
        try {
            return s.isEmpty() ? 0 : Long.parseLong(s);
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    /**
     * "0.10" > "0.9"; missing parts count as 0; a pre-release comes before its release
     * ("1.1.0" > "1.1.0b1" > "1.0.1", and "1.1.0b2" > "1.1.0b1").
     */
    static int compare(String a, String b) {
        long[] x = key(a), y = key(b);
        int nx = x.length - 2, ny = y.length - 2, n = Math.max(nx, ny);
        for (int i = 0; i < n; i++) {
            long p = i < nx ? x[i] : 0, q = i < ny ? y[i] : 0;
            if (p != q) {
                return p < q ? -1 : 1;
            }
        }
        for (int i = 0; i < 2; i++) {
            long p = x[nx + i], q = y[ny + i];
            if (p != q) {
                return p < q ? -1 : 1;
            }
        }
        return 0;
    }

    /** The version in a release asset's name, or null when it isn't the app. */
    static String apkVersion(String assetName) {
        Matcher m = APK.matcher(assetName == null ? "" : assetName);
        return m.matches() ? m.group(1) : null;
    }

    /**
     * Is this one of the repository's own release downloads? GitHub owner and repository names
     * aren't case-sensitive, and its API answers in its own spelling: compared without case.
     */
    static boolean fromRelease(String url, String downloadPrefix) {
        return url != null && downloadPrefix != null && !downloadPrefix.isEmpty()
                && url.toLowerCase(Locale.ROOT).startsWith(downloadPrefix.toLowerCase(Locale.ROOT))
                && !url.contains("..") && !url.contains("@");
    }

    /**
     * May a download (or a redirect on its way) come from here? HTTPS only, from GitHub's own
     * download hosts (a "*.githubusercontent.com" name or one listed).
     */
    static boolean allowedHost(String url, boolean httpsOnly, String[] hosts) {
        URI u;
        try {
            u = new URI(url);
        } catch (Exception e) {
            return false;
        }
        String scheme = u.getScheme() == null ? "" : u.getScheme().toLowerCase(Locale.ROOT);
        String host = u.getHost() == null ? "" : u.getHost().toLowerCase(Locale.ROOT);
        if (host.isEmpty() || u.getUserInfo() != null || !(scheme.equals("https") || (!httpsOnly && scheme.equals("http")))) {
            return false;
        }
        if (host.endsWith(".githubusercontent.com")) {
            return true;
        }
        for (String h : hosts) {
            if (host.equals(h.toLowerCase(Locale.ROOT))) {
                return true;
            }
        }
        return false;
    }

    /** "sha256:ab12…" (GitHub's asset digest) → "ab12…"; anything else → "". */
    static String digestHex(String digest) {
        String d = digest == null ? "" : digest.trim().toLowerCase(Locale.ROOT);
        String hex = d.startsWith("sha256:") ? d.substring(7) : "";
        return hex.matches("[0-9a-f]{64}") ? hex : "";
    }

    /** The SHA-256 a SHA256SUMS.txt gives for a file ("<hash>  <name>" or "<hash> *<name>"), or "". */
    static String sumFor(String sums, String fileName) {
        if (sums == null || fileName == null) {
            return "";
        }
        for (String line : sums.split("\\r?\\n")) {
            String t = line.trim();
            Matcher m = Pattern.compile("^([0-9a-fA-F]{64})\\s+\\*?(.+)$").matcher(t);
            if (m.matches() && m.group(2).trim().equals(fileName)) {
                return m.group(1).toLowerCase(Locale.ROOT);
            }
        }
        return "";
    }

    static String hex(byte[] b) {
        StringBuilder s = new StringBuilder(b.length * 2);
        for (byte x : b) {
            s.append(String.format(Locale.ROOT, "%02x", x));
        }
        return s.toString();
    }
}
