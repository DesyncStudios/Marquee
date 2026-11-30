package app.marquee;

/**
 * The update rules (UpdateRules): version order with pre-releases, the release asset, the
 * addresses a download may come from, and the published SHA-256. Run by tests\run-tests.ps1.
 */
public final class UpdateRulesTest {
    private static int failures = 0;
    private static final String PREFIX = "https://github.com/DesyncStudios/Marquee/releases/download/";
    private static final String[] HOSTS = {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"};

    public static void main(String[] args) {
        // versions: a pre-release comes before its release
        newer("1.1.0", "1.1.0b1");
        newer("1.1.0b1", "1.0.1");
        newer("1.0.2", "1.0.1");
        newer("1.1.0b1", "1.0.2");
        newer("1.1.0b2", "1.1.0b1");
        newer("1.1.0rc1", "1.1.0b9");
        newer("1.1.0b1", "1.1.0a3");
        newer("1.1.0a1", "1.1.0.dev4");
        newer("1.0.10", "1.0.9");
        newer("1.1", "1.0.9");
        newer("2.0.0", "1.99.99");
        check("1.1.0-beta.2 is the same as 1.1.0b2", 0, UpdateRules.compare("1.1.0-beta.2", "1.1.0b2"));
        check("1.1 is the same as 1.1.0", 0, UpdateRules.compare("1.1", "1.1.0"));
        check("v1.0.1 reads like 1.0.1", 0, UpdateRules.compare("v1.0.1", "1.0.1"));
        check("1.0.1 isn't newer than 1.0.1", 0, UpdateRules.compare("1.0.1", "1.0.1"));
        check("1.1.0b2 isn't newer than 1.1.0", -1, UpdateRules.compare("1.1.0b2", "1.1.0"));

        // the release asset
        check("a release's APK", "1.0.1", UpdateRules.apkVersion("Marquee-Android-1.0.1.apk"));
        check("a beta's APK", "1.1.0b2", UpdateRules.apkVersion("Marquee-Android-1.1.0b2.apk"));
        check("a dashed beta's APK", "1.1.0-beta.3", UpdateRules.apkVersion("Marquee-Android-1.1.0-beta.3.apk"));
        check("the Windows installer isn't the app", null, UpdateRules.apkVersion("MarqueeSetup-1.0.1.exe"));
        check("an .aab isn't the app", null, UpdateRules.apkVersion("Marquee-Android-1.0.1.aab"));
        check("a name with more after it", null, UpdateRules.apkVersion("Marquee-Android-1.0.1.apk.zip"));

        // where it may come from
        check("the repo's own release download", true, UpdateRules.fromRelease(PREFIX + "v1.1.0/Marquee-Android-1.1.0.apk", PREFIX));
        check("the same, in other case", true, UpdateRules.fromRelease("https://github.com/desyncstudios/marquee/releases/download/v1/Marquee-Android-1.1.0.apk", PREFIX));
        check("another repository", false, UpdateRules.fromRelease("https://github.com/someone/marquee/releases/download/v1/Marquee-Android-1.1.0.apk", PREFIX));
        check("plain http", false, UpdateRules.fromRelease("http://github.com/DesyncStudios/Marquee/releases/download/v1/x.apk", PREFIX));
        check("a look-alike host", false, UpdateRules.fromRelease("https://github.com.example.org/DesyncStudios/Marquee/releases/download/v1/x.apk", PREFIX));
        check("a path that climbs out", false, UpdateRules.fromRelease(PREFIX + "../../other/x.apk", PREFIX));
        check("GitHub's download host", true, UpdateRules.allowedHost("https://release-assets.githubusercontent.com/github-production-release-asset/1/2?x=1", true, HOSTS));
        check("another githubusercontent host", true, UpdateRules.allowedHost("https://objects.githubusercontent.com/a/b", true, HOSTS));
        check("a redirect to plain http", false, UpdateRules.allowedHost("http://objects.githubusercontent.com/a/b", true, HOSTS));
        check("a redirect elsewhere", false, UpdateRules.allowedHost("https://downloads.example.org/x.apk", true, HOSTS));
        check("a host that only ends like GitHub's", false, UpdateRules.allowedHost("https://evilgithubusercontent.com/x.apk", true, HOSTS));
        check("a user name in the address", false, UpdateRules.allowedHost("https://user@github.com/x.apk", true, HOSTS));
        check("http, only where a test allows it", true, UpdateRules.allowedHost("http://10.0.2.2:8297/x.apk", false, new String[]{"10.0.2.2"}));

        // the published SHA-256
        String h = "9d58480761115ed77948a19b87ef176e4ad3e49f7194e817d01c1e73d8535af2";
        check("GitHub's asset digest", h, UpdateRules.digestHex("sha256:" + h.toUpperCase()));
        check("another kind of digest", "", UpdateRules.digestHex("sha512:" + h));
        check("a short digest", "", UpdateRules.digestHex("sha256:abc"));
        String sums = "0000000000000000000000000000000000000000000000000000000000000000  MarqueeSetup-1.1.0.exe\n"
                + h.toUpperCase() + " *Marquee-Android-1.1.0.apk\r\n";
        check("a SHA256SUMS line (binary marker, upper case)", h, UpdateRules.sumFor(sums, "Marquee-Android-1.1.0.apk"));
        check("a file not in SHA256SUMS", "", UpdateRules.sumFor(sums, "Marquee-Android-1.0.1.apk"));
        check("a file name that's only a prefix", "", UpdateRules.sumFor(sums, "Marquee-Android-1.1.0"));
        check("hex", "00ff10", UpdateRules.hex(new byte[]{0, (byte) 255, 16}));

        if (failures > 0) {
            System.out.println(failures + " UpdateRules test(s) failed");
            System.exit(1);
        }
        System.out.println("UpdateRules: all tests passed");
    }

    private static void newer(String a, String b) {
        check(a + " > " + b, 1, UpdateRules.compare(a, b));
        check(b + " < " + a, -1, UpdateRules.compare(b, a));
    }

    private static void check(String what, Object want, Object got) {
        boolean ok = want == null ? got == null : want.equals(got);
        System.out.println((ok ? "  ok    " : "  FAIL  ") + what + (ok ? "" : " (wanted " + want + ", got " + got + ")"));
        if (!ok) {
            failures++;
        }
    }
}
