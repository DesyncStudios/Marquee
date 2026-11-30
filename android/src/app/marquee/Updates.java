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

/**
 * There's no app store to deliver updates, so the app asks GitHub itself: at
 * most once a day (or when About → Check for updates is pressed) it reads the
 * latest release of {@link BuildInfo#UPDATE_REPO} and remembers a newer
 * Marquee-Android-<version>.apk if there is one, with the SHA-256 GitHub
 * publishes for it. Nothing is downloaded or installed until the person taps
 * Update (see {@link Updater}), and Android still asks them to confirm.
 */
final class Updates {
    /** A release found on GitHub: the APK's version, address, name, size and SHA-256. */
    static final class Release {
        final String version, url, name, sha256, sumsUrl, page;
        final long size;

        Release(String version, String url, String name, long size, String sha256, String sumsUrl, String page) {
            this.version = version;
            this.url = url;
            this.name = name;
            this.size = size;
            this.sha256 = sha256;
            this.sumsUrl = sumsUrl;
            this.page = page;
        }
    }

    /** What a check found: a newer release, or why there's none (null when up to date). */
    static final class Check {
        final Release release;
        final String error;

        Check(Release release, String error) {
            this.release = release;
            this.error = error;
        }
    }

    private static final long DAY = 24L * 60 * 60 * 1000;

    private Updates() {
    }

    private static SharedPreferences sp(Context c) {
        return c.getSharedPreferences("updates", Context.MODE_PRIVATE);
    }

    /** The last release found, newer than this copy, unless the person dismissed it (no network). */
    static Release pending(Context c) {
        Release r = found(c);
        return r == null || r.version.equals(sp(c).getString("dismissed", "")) ? null : r;
    }

    /** The last release found that's newer than this copy, dismissed or not (no network). */
    static Release found(Context c) {
        SharedPreferences p = sp(c);
        String v = p.getString("version", ""), url = p.getString("url", "");
        if (v.isEmpty() || url.isEmpty() || UpdateRules.compare(v, BuildInfo.VERSION) <= 0) {
            return null;
        }
        return new Release(v, url, p.getString("name", "Marquee-Android-" + v + ".apk"), p.getLong("size", 0),
                p.getString("sha256", ""), p.getString("sums", ""), p.getString("page", releasesPage()));
    }

    static void dismiss(Context c, String version) {
        sp(c).edit().putString("dismissed", version).apply();
    }

    /** Checked by hand: show the release on Home again even if it was dismissed. */
    static void undismiss(Context c) {
        sp(c).edit().remove("dismissed").apply();
    }

    static String releasesPage() {
        return BuildInfo.REPO_URL + "/releases";
    }

    /** Ask GitHub if it's been a day. Blocking: call off the main thread. */
    static void checkIfDue(Context c) {
        if (!BuildInfo.UPDATE_REPO.isEmpty() && System.currentTimeMillis() - sp(c).getLong("checked", 0) >= DAY) {
            check(c);
        }
    }

    /** Ask GitHub now (About → Check for updates). Blocking: call off the main thread. */
    static Check check(Context c) {
        if (BuildInfo.UPDATE_REPO.isEmpty()) {
            return new Check(null, "This copy of Marquee doesn't check for updates.");
        }
        SharedPreferences p = sp(c);
        long now = System.currentTimeMillis();
        HttpURLConnection conn = null;
        try {
            conn = (HttpURLConnection) new URL(BuildInfo.UPDATE_API + "/repos/" + BuildInfo.UPDATE_REPO + "/releases/latest").openConnection();
            conn.setConnectTimeout(8000);
            conn.setReadTimeout(12000);
            conn.setRequestProperty("Accept", "application/vnd.github+json");
            conn.setRequestProperty("X-GitHub-Api-Version", "2022-11-28");
            conn.setRequestProperty("User-Agent", "MarqueeAndroid/" + BuildInfo.VERSION);
            int code = conn.getResponseCode();
            if (code == 404) {   // nothing published yet
                p.edit().putLong("checked", now).apply();
                return new Check(null, null);
            }
            if (code == 403 || code == 429) {
                return new Check(null, "GitHub is limiting checks from this network right now. Try again in an hour.");
            }
            if (code != 200) {
                return new Check(null, "GitHub didn't answer the update check properly. Try again later.");
            }
            JSONObject rel = new JSONObject(new String(readAll(conn.getInputStream(), 2 * 1024 * 1024), StandardCharsets.UTF_8));
            Release best = rel.optBoolean("draft") || rel.optBoolean("prerelease") ? null : pick(rel);
            SharedPreferences.Editor e = p.edit().putLong("checked", now);
            if (best != null) {
                e.putString("version", best.version).putString("url", best.url).putString("name", best.name)
                        .putLong("size", best.size).putString("sha256", best.sha256).putString("sums", best.sumsUrl)
                        .putString("page", best.page);
            } else {   // the latest release has no app in it (or was a pre-release): nothing to offer
                e.remove("version").remove("url");
            }
            e.apply();
            return new Check(best != null && UpdateRules.compare(best.version, BuildInfo.VERSION) > 0 ? best : null, null);
        } catch (Exception ignored) {
            return new Check(null, "Couldn't reach GitHub. Check the internet connection and try again.");
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    /** The newest Marquee-Android-<version>.apk in a release, from the repository's own downloads. */
    private static Release pick(JSONObject rel) {
        JSONArray assets = rel.optJSONArray("assets");
        String best = "", url = "", name = "", sha = "", sums = "";
        long size = 0;
        for (int i = 0; assets != null && i < assets.length(); i++) {
            JSONObject a = assets.optJSONObject(i);
            if (a == null) {
                continue;
            }
            String n = a.optString("name", ""), u = a.optString("browser_download_url", "");
            if (!UpdateRules.fromRelease(u, BuildInfo.UPDATE_DOWNLOAD_PREFIX)) {
                continue;
            }
            if (n.equals(UpdateRules.SUMS)) {
                sums = u;
                continue;
            }
            String v = UpdateRules.apkVersion(n);
            if (v != null && (best.isEmpty() || UpdateRules.compare(v, best) > 0)) {
                best = v;
                url = u;
                name = n;
                size = a.optLong("size", 0);
                sha = UpdateRules.digestHex(a.optString("digest", ""));
            }
        }
        if (best.isEmpty()) {
            return null;
        }
        String page = rel.optString("html_url", "");
        if (!page.toLowerCase(java.util.Locale.ROOT).startsWith(BuildInfo.REPO_URL.toLowerCase(java.util.Locale.ROOT) + "/")) {
            page = releasesPage();
        }
        return new Release(best, url, name, size, sha, sums, page);
    }

    static byte[] readAll(InputStream in, int max) throws java.io.IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        try (InputStream i = in) {
            while ((n = i.read(buf)) != -1) {
                out.write(buf, 0, n);
                if (out.size() > max) {
                    throw new java.io.IOException("too big");
                }
            }
        }
        return out.toByteArray();
    }

    /** Version order, pre-releases included (see {@link UpdateRules#compare}). */
    static int compare(String a, String b) {
        return UpdateRules.compare(a, b);
    }
}
