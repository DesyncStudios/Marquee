package app.marquee;

/** The app's version. build.ps1 reads it from here for the APK's versionName / versionCode. */
public final class BuildInfo {
    public static final String VERSION = "1.0.0";
    public static final int VERSION_CODE = 7;

    /**
     * Where releases are published, as "owner/repository" on GitHub. The app
     * checks the latest release once a day and offers a newer
     * Marquee-Android-<version>.apk. Empty: no update checks.
     */
    public static final String UPDATE_REPO = "DesyncStudios/marquee";

    /** Marquee's source (About links to it and to its LICENSE). */
    public static final String REPO_URL = "https://github.com/DesyncStudios/marquee";

    private BuildInfo() {
    }
}
