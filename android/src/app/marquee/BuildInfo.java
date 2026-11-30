package app.marquee;

/** The app's version. build.ps1 reads it from here for the APK's versionName / versionCode. */
public final class BuildInfo {
    public static final String VERSION = "1.0.3";
    public static final int VERSION_CODE = 10;

    /**
     * Where releases are published, as "owner/repository" on GitHub. The app
     * checks the latest release once a day and offers a newer
     * Marquee-Android-<version>.apk, which it downloads, checks and hands to
     * Android's installer. Empty: no update checks.
     */
    public static final String UPDATE_REPO = "DesyncStudios/Marquee";

    /** Marquee's source (About links to it and to its LICENSE). */
    public static final String REPO_URL = "https://github.com/DesyncStudios/Marquee";

    /** GitHub's API, which says what the latest release is. */
    static final String UPDATE_API = "https://api.github.com";
    /** An update comes only from the repository's own release downloads… */
    static final String UPDATE_DOWNLOAD_PREFIX = "https://github.com/" + UPDATE_REPO + "/releases/download/";
    /** …over HTTPS, through GitHub's own download hosts (and any *.githubusercontent.com). */
    static final boolean UPDATE_HTTPS_ONLY = true;
    static final String[] UPDATE_HOSTS = {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"};

    private BuildInfo() {
    }
}
