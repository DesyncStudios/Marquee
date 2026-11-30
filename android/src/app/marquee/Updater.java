package app.marquee;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashSet;
import java.util.Set;

/**
 * One-tap updates. Update downloads the release's Marquee-Android-<version>.apk inside the
 * app, from the repository's own release downloads over HTTPS only, and checks it before
 * Android sees it:
 * <ul>
 * <li>its size and SHA-256 match what GitHub published (the asset's digest, or the release's
 * SHA256SUMS.txt); a release with neither isn't installed;</li>
 * <li>it's app.marquee, newer than this copy, and signed with the same certificate as this
 * copy (Desync Studios' key).</li>
 * </ul>
 * Then it opens Android's own install screen (through {@link UpdateFiles}); the person still
 * confirms there, as Android requires. The first time, Android asks them to let Marquee
 * install apps. Every problem is said in plain words, and nothing half-checked is kept.
 */
final class Updater {
    enum State { IDLE, DOWNLOADING, CHECKING, NEEDS_PERMISSION, READY, ERROR }

    interface Listener {
        /** Something changed (on the main thread). */
        void onUpdater();
    }

    private static final long MAX_BYTES = 150L * 1024 * 1024;   // far above any Marquee APK
    private static final int MAX_REDIRECTS = 5;
    private static final Updater ME = new Updater();

    static Updater get() {
        return ME;
    }

    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile Listener listener;
    volatile State state = State.IDLE;
    volatile int percent = -1;
    volatile String version = "", error = "";
    /** When the error is that the release can't be checked: its page, to get it by hand. */
    volatile String errorPage = "";
    private volatile File ready;
    private volatile boolean launch;

    private Updater() {
    }

    void setListener(Listener l) {
        listener = l;
    }

    private void changed() {
        main.post(() -> {
            Listener l = listener;
            if (l != null) {
                l.onUpdater();
            }
        });
    }

    boolean busy() {
        return state == State.DOWNLOADING || state == State.CHECKING;
    }

    /** Update: download and check, then Android's install screen. */
    synchronized void start(Activity a, Updates.Release r) {
        if (busy()) {
            return;
        }
        version = r.version;
        error = "";
        errorPage = "";
        percent = -1;
        File f = ready;
        if (f != null && f.isFile() && f.getName().equals(r.name)) {   // already downloaded and checked
            install(a);
            return;
        }
        state = State.DOWNLOADING;
        changed();
        final Context app = a.getApplicationContext();
        new Thread(() -> run(app, r), "marquee-update").start();
    }

    /** Back to the plain "is out" line (after an error the person closed). */
    void reset() {
        if (!busy()) {
            state = State.IDLE;
            error = "";
            errorPage = "";
            changed();
        }
    }

    /** Ready the first time: open the install screen by itself, once. */
    boolean takeLaunch() {
        boolean l = launch;
        launch = false;
        return l;
    }

    private static final class Fail extends Exception {
        final boolean page;

        Fail(String message) {
            this(message, false);
        }

        Fail(String message, boolean page) {
            super(message);
            this.page = page;
        }
    }

    private void run(Context app, Updates.Release r) {
        File dir = UpdateFiles.dir(app);
        File out = new File(dir, r.name), part = new File(dir, r.name + ".part");
        try {
            if (!dir.isDirectory() && !dir.mkdirs()) {
                throw new Fail("There isn't room on this phone to download the update.");
            }
            File[] old = dir.listFiles();
            for (File f : old == null ? new File[0] : old) {
                if (!f.getName().equals(r.name)) {
                    //noinspection ResultOfMethodCallIgnored
                    f.delete();
                }
            }
            // what the download has to match
            String want = r.sha256;
            if (want.isEmpty() && !r.sumsUrl.isEmpty()) {
                want = UpdateRules.sumFor(new String(fetchSmall(r.sumsUrl), StandardCharsets.UTF_8), r.name);
            }
            if (want.isEmpty()) {
                throw new Fail("This release has no checksum to check the download against, so Marquee won't install it. "
                        + "You can get it from the releases page instead.", true);
            }
            if (!(out.isFile() && want.equals(sha256(out)))) {
                //noinspection ResultOfMethodCallIgnored
                out.delete();
                download(r, part);
                state = State.CHECKING;
                changed();
                if (r.size > 0 && part.length() != r.size) {
                    throw new Fail("The download wasn't the size GitHub published, so it was deleted. Try again.");
                }
                if (!want.equals(sha256(part))) {
                    throw new Fail("The download didn't match what GitHub published, so it was deleted. Try again.");
                }
                if (!part.renameTo(out)) {
                    throw new Fail("There isn't room on this phone to keep the update.");
                }
            } else {
                state = State.CHECKING;
                changed();
            }
            String why = checkApk(app, out);
            if (why != null) {
                //noinspection ResultOfMethodCallIgnored
                out.delete();
                throw new Fail(why);
            }
            ready = out;
            launch = true;
            state = State.READY;
        } catch (Fail f) {
            //noinspection ResultOfMethodCallIgnored
            part.delete();
            error = f.getMessage();
            errorPage = f.page ? r.page : "";
            state = State.ERROR;
        } catch (Exception e) {
            //noinspection ResultOfMethodCallIgnored
            part.delete();
            error = "The download stopped part way. Check the internet connection and try again.";
            errorPage = "";
            state = State.ERROR;
        }
        changed();
    }

    /** The release's APK, from its own address (and GitHub's download hosts) only, over HTTPS. */
    private void download(Updates.Release r, File part) throws Exception {
        HttpURLConnection c = open(r.url);
        try {
            long total = c.getContentLengthLong() > 0 ? c.getContentLengthLong() : r.size;
            if (total > MAX_BYTES) {
                throw new Fail("The download was bigger than any Marquee release, so it was stopped.");
            }
            long done = 0;
            int shown = -1;
            byte[] buf = new byte[64 * 1024];
            try (InputStream in = c.getInputStream(); OutputStream o = new FileOutputStream(part)) {
                int n;
                while ((n = in.read(buf)) != -1) {
                    o.write(buf, 0, n);
                    done += n;
                    if (done > MAX_BYTES) {
                        throw new Fail("The download was bigger than any Marquee release, so it was stopped.");
                    }
                    int p = total > 0 ? (int) Math.min(100, done * 100 / total) : -1;
                    if (p != shown) {
                        shown = p;
                        percent = p;
                        changed();
                    }
                }
            }
        } finally {
            c.disconnect();
        }
    }

    /** A small text file from the release (SHA256SUMS.txt), with the same rules. */
    private static byte[] fetchSmall(String url) throws Exception {
        HttpURLConnection c = open(url);
        try {
            return Updates.readAll(c.getInputStream(), 256 * 1024);
        } finally {
            c.disconnect();
        }
    }

    /** Opens a release download, following redirects only to GitHub's own hosts over HTTPS. */
    private static HttpURLConnection open(String url) throws Exception {
        if (!UpdateRules.fromRelease(url, BuildInfo.UPDATE_DOWNLOAD_PREFIX) || !allowed(url)) {
            throw new Fail("The update isn't one of Marquee's own release downloads, so it wasn't downloaded.");
        }
        String u = url;
        for (int hop = 0; hop <= MAX_REDIRECTS; hop++) {
            HttpURLConnection c = (HttpURLConnection) new URL(u).openConnection();
            c.setInstanceFollowRedirects(false);
            c.setConnectTimeout(10000);
            c.setReadTimeout(30000);
            c.setRequestProperty("Accept", "application/octet-stream");
            c.setRequestProperty("User-Agent", "MarqueeAndroid/" + BuildInfo.VERSION);
            int code = c.getResponseCode();
            if (code == 301 || code == 302 || code == 303 || code == 307 || code == 308) {
                String loc = c.getHeaderField("Location");
                c.disconnect();
                if (loc == null) {
                    break;
                }
                u = new URL(new URL(u), loc).toString();
                if (!allowed(u)) {
                    throw new Fail("The download tried to come from somewhere other than GitHub, so it was stopped.");
                }
                continue;
            }
            if (code != 200) {
                c.disconnect();
                throw new Fail("GitHub didn't send the update. Try again later.");
            }
            return c;
        }
        throw new Fail("GitHub didn't send the update. Try again later.");
    }

    private static boolean allowed(String url) {
        return UpdateRules.allowedHost(url, BuildInfo.UPDATE_HTTPS_ONLY, BuildInfo.UPDATE_HOSTS);
    }

    private static String sha256(File f) throws Exception {
        MessageDigest d = MessageDigest.getInstance("SHA-256");
        byte[] buf = new byte[64 * 1024];
        try (InputStream in = new FileInputStream(f)) {
            int n;
            while ((n = in.read(buf)) != -1) {
                d.update(buf, 0, n);
            }
        }
        return UpdateRules.hex(d.digest());
    }

    /** null when the APK is a newer Marquee signed like this copy; else why it was refused. */
    @SuppressWarnings("deprecation")
    private static String checkApk(Context c, File apk) {
        PackageManager pm = c.getPackageManager();
        int flags = Build.VERSION.SDK_INT >= 28 ? PackageManager.GET_SIGNING_CERTIFICATES : PackageManager.GET_SIGNATURES;
        PackageInfo got = pm.getPackageArchiveInfo(apk.getPath(), flags);
        if (got == null) {
            return "The download isn't an Android app, so it was deleted.";
        }
        if (!c.getPackageName().equals(got.packageName)) {
            return "The download isn't Marquee for Android, so it was deleted.";
        }
        long code = Build.VERSION.SDK_INT >= 28 ? got.getLongVersionCode() : got.versionCode;
        if (code <= BuildInfo.VERSION_CODE) {
            return "The download isn't newer than this copy of Marquee, so it was deleted.";
        }
        try {
            Set<String> have = certs(Build.VERSION.SDK_INT >= 28
                    ? (got.signingInfo == null ? null : got.signingInfo.getApkContentsSigners()) : got.signatures);
            PackageInfo me = pm.getPackageInfo(c.getPackageName(), flags);
            Set<String> mine = certs(Build.VERSION.SDK_INT >= 28 ? me.signingInfo.getApkContentsSigners() : me.signatures);
            if (have.isEmpty() || !have.equals(mine)) {
                return "The download isn't signed by Desync Studios, so it was deleted.";
            }
        } catch (Exception e) {
            return "The download isn't signed by Desync Studios, so it was deleted.";
        }
        return null;
    }

    private static Set<String> certs(Signature[] sigs) throws Exception {
        Set<String> out = new HashSet<>();
        for (Signature s : sigs == null ? new Signature[0] : sigs) {
            out.add(UpdateRules.hex(MessageDigest.getInstance("SHA-256").digest(s.toByteArray())));
        }
        return out;
    }

    /** Android's install screen for the checked APK (asks to let Marquee install apps first). */
    void install(Activity a) {
        File f = ready;
        if (f == null || !f.isFile()) {
            state = State.IDLE;
            changed();
            return;
        }
        if (Build.VERSION.SDK_INT >= 26 && !a.getPackageManager().canRequestPackageInstalls()) {
            state = State.NEEDS_PERMISSION;
            changed();
            return;
        }
        Intent i = new Intent(Intent.ACTION_VIEW)
                .setDataAndType(UpdateFiles.uri(f.getName()), UpdateFiles.APK_TYPE)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            a.startActivity(i);
            state = State.READY;
        } catch (ActivityNotFoundException e) {
            error = "This phone has no app installer Marquee can open.";
            errorPage = "";
            state = State.ERROR;
        }
        changed();
    }

    /** Android's "Install unknown apps" switch for Marquee. */
    void allow(Activity a) {
        try {
            a.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + a.getPackageName())));
        } catch (ActivityNotFoundException e) {
            a.startActivity(new Intent(Settings.ACTION_SECURITY_SETTINGS));
        }
    }

    /** Allowed now (back from Android's settings)? */
    boolean canInstall(Activity a) {
        return Build.VERSION.SDK_INT < 26 || a.getPackageManager().canRequestPackageInstalls();
    }

    /** Updates already installed (this copy is that version or newer), and half downloads, are deleted. */
    static void cleanup(Context c) {
        if (ME.busy()) {
            return;
        }
        File[] files = UpdateFiles.dir(c).listFiles();
        for (File f : files == null ? new File[0] : files) {
            String v = UpdateRules.apkVersion(f.getName());
            if (v == null || UpdateRules.compare(v, BuildInfo.VERSION) <= 0) {
                //noinspection ResultOfMethodCallIgnored
                f.delete();
            }
        }
    }
}
