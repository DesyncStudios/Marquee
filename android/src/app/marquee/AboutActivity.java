package app.marquee;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.graphics.Insets;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.security.MessageDigest;
import java.util.Locale;

/**
 * About Marquee: the version, who makes it (Desync Studios, with its
 * wordmark, kept apart from Marquee's own logo), the licence (source
 * available, PolyForm Strict 1.0.0) and the third-party licences.
 */
public class AboutActivity extends Activity {
    private static final String LICENCE_URL = BuildInfo.REPO_URL + "/blob/main/LICENSE";

    static void open(Activity a) {
        a.startActivity(new Intent(a, AboutActivity.class));
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        K.init(this);
        Ui.edgeToEdgeWindow(this);
        ScrollView sv = new ScrollView(this);
        sv.setDefaultFocusHighlightEnabled(false);
        sv.setBackgroundColor(K.GROUND);
        sv.setVerticalScrollBarEnabled(false);
        sv.setClipToPadding(true); // nothing scrolls under the status bar
        LinearLayout c = K.col(this);
        sv.addView(c);
        setContentView(sv);
        sv.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                v.setPadding(i.left, i.top, i.right, 0);
                c.setPadding(0, 0, 0, i.bottom + K.dp(32));
            } else {
                v.setPadding(0, insets.getSystemWindowInsetTop(), 0, 0);
                c.setPadding(0, 0, 0, insets.getSystemWindowInsetBottom() + K.dp(32));
            }
            return insets;
        });

        // top bar
        LinearLayout bar = K.row(this);
        bar.setPadding(K.dp(8), K.dp(10), K.dp(12), 0);
        bar.addView(K.iconButton(this, R.drawable.i_back, "Back", v -> finish()));
        TextView title = K.text(this, "About", 17, K.INK, K.SEMIBOLD);
        title.setAccessibilityHeading(true);
        bar.addView(title, K.margins(K.lp(K.WRAP, K.WRAP), 4, 0, 0, 0));
        c.addView(bar);

        // the product
        LinearLayout product = K.row(this);
        LogoView logo = new LogoView(this, 14);
        product.addView(logo, K.lp(K.dp(56), K.dp(56)));
        LinearLayout pt = K.col(this);
        TextView name = K.text(this, "Marquee", 28, K.INK, K.SEMIBOLD);
        name.setLetterSpacing(-0.035f);
        pt.addView(name);
        pt.addView(K.mono(this, "Version " + BuildInfo.VERSION + " for Android", 12, K.SUBTLE), K.margins(K.lp(K.WRAP, K.WRAP), 0, 6, 0, 0));
        product.addView(pt, K.margins(K.lp(0, K.WRAP, 1f), 16, 0, 0, 0));
        c.addView(product, Screen.gutter(24));
        TextView lead = K.text(this, "Your Jellyfin server at a glance: what's playing, the drives, your Discord bot and the controls you need away from your PC.",
                15, K.MUTED, K.REGULAR);
        K.lineHeight(lead, 22);
        c.addView(lead, Screen.gutter(18));

        // who makes it: the wordmark, 48 dp tall, with clear space around it
        LinearLayout maker = K.col(this);
        maker.addView(K.section(this, "01", "Made by", null, null));
        ImageView mark = new ImageView(this);
        mark.setImageResource(R.drawable.desync_wordmark_white);
        mark.setAdjustViewBounds(true);
        mark.setScaleType(ImageView.ScaleType.FIT_START);
        mark.setContentDescription("Desync Studios");
        LinearLayout.LayoutParams mp = K.lp(K.WRAP, K.dp(48));
        mp.setMargins(0, K.dp(28), 0, K.dp(24));
        maker.addView(mark, mp);
        maker.addView(K.text(this, "Made by Desync Studios", 15, K.INK, K.MEDIUM));
        maker.addView(K.text(this, "© 2026 Desync Studios", 13, K.SUBTLE, K.REGULAR), K.margins(K.lp(K.WRAP, K.WRAP), 0, 4, 0, 0));
        c.addView(maker, Screen.gutter(36));

        // the licence
        LinearLayout lic = K.col(this);
        lic.addView(K.section(this, "02", "Licence", null, null));
        lic.addView(K.text(this, "Source available", 15, K.INK, K.SEMIBOLD), K.margins(K.lp(K.WRAP, K.WRAP), 0, 10, 0, 0));
        TextView lt = K.text(this, "Marquee's source is published under the PolyForm Strict License 1.0.0. You're free to read it and to run Marquee. "
                + "Changed copies and redistribution aren't allowed.", 14, K.MUTED, K.REGULAR);
        K.lineHeight(lt, 20);
        lic.addView(lt, K.margins(K.lp(K.MATCH, K.WRAP), 0, 6, 0, 0));
        lic.addView(link("Read the licence", v -> WebActivity.outside(this, LICENCE_URL)), K.margins(K.lp(K.MATCH, K.WRAP), 0, 8, 0, 0));
        lic.addView(link("Source on GitHub", v -> WebActivity.outside(this, BuildInfo.REPO_URL)), K.margins(K.lp(K.MATCH, K.WRAP), 0, 4, 0, 0));
        TextView logoNote = K.text(this, "The Desync Studios logo isn't covered by Marquee's licence. All rights reserved by Desync Studios.",
                12, K.SUBTLE, K.REGULAR);
        K.lineHeight(logoNote, 17);
        lic.addView(logoNote, K.margins(K.lp(K.MATCH, K.WRAP), 0, 6, 0, 0));
        c.addView(lic, Screen.gutter(36));

        // third-party licences
        LinearLayout third = K.col(this);
        third.addView(K.section(this, "03", "Third-party licences", null, null));
        third.addView(licenceRow("Geist", "SIL Open Font License 1.1 · The Geist Project Authors", R.raw.ofl_geist));
        third.addView(K.hairline(this));
        third.addView(licenceRow("Geist Mono", "SIL Open Font License 1.1 · The Geist Project Authors", R.raw.ofl_geist_mono));
        third.addView(K.hairline(this));
        third.addView(licenceRow("Instrument Serif", "SIL Open Font License 1.1 · The Instrument Serif Project Authors", R.raw.ofl_instrument_serif));
        third.addView(K.hairline(this));
        c.addView(third, Screen.gutter(36));

        // this copy of the app: where updates come from, and the signature to check a download against
        LinearLayout copy = K.col(this);
        copy.addView(K.section(this, "04", "This copy", null, null));
        if (!BuildInfo.UPDATE_REPO.isEmpty()) {
            copy.addView(link("Check for updates", v -> checkNow()), K.margins(K.lp(K.MATCH, K.WRAP), 0, 8, 0, 0));
            copy.addView(link("Releases on GitHub", v -> WebActivity.outside(this, BuildInfo.REPO_URL + "/releases")),
                    K.margins(K.lp(K.MATCH, K.WRAP), 0, 4, 0, 0));
        }
        copy.addView(K.text(this, "Signing certificate (SHA-256)", 13, K.MUTED, K.REGULAR), K.margins(K.lp(K.WRAP, K.WRAP), 0, 10, 0, 0));
        TextView cert = K.mono(this, certificate(), 12, K.INK);
        K.lineHeight(cert, 18);
        cert.setTextIsSelectable(true);
        copy.addView(cert, K.margins(K.lp(K.MATCH, K.WRAP), 0, 6, 0, 0));
        TextView cn = K.text(this, "Downloads from the releases page carry this same certificate; Android only updates the app from a copy signed with it.",
                12, K.SUBTLE, K.REGULAR);
        K.lineHeight(cn, 17);
        copy.addView(cn, K.margins(K.lp(K.MATCH, K.WRAP), 0, 6, 0, 0));
        c.addView(copy, Screen.gutter(36));
    }

    private TextView link(String text, View.OnClickListener l) {
        TextView t = K.text(this, text, 14, K.SIGNAL, K.MEDIUM);
        t.setMinHeight(K.dp(44));
        t.setGravity(Gravity.CENTER_VERTICAL);
        t.setOnClickListener(l);
        K.ripple(t, 8);
        return t;
    }

    private LinearLayout licenceRow(String font, String licence, int raw) {
        LinearLayout r = K.row(this);
        r.setMinimumHeight(K.dp(60));
        r.setPadding(0, K.dp(8), 0, K.dp(8));
        LinearLayout t = K.col(this);
        t.addView(K.text(this, font, 15, K.INK, K.REGULAR));
        TextView l = K.text(this, licence, 12, K.SUBTLE, K.REGULAR);
        K.lineHeight(l, 17);
        t.addView(l, K.margins(K.lp(K.MATCH, K.WRAP), 0, 3, 0, 0));
        r.addView(t, K.lp(0, K.WRAP, 1f));
        r.addView(K.icon(this, R.drawable.i_chevron, 16, K.FAINT));
        r.setContentDescription(font + ", " + licence + ". Shows the licence.");
        r.setOnClickListener(v -> showText(font, raw));
        K.ripple(r);
        return r;
    }

    private void showText(String title, int raw) {
        String text;
        try (InputStream in = getResources().openRawResource(raw)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
            text = out.toString("UTF-8");
        } catch (Exception e) {
            text = "SIL Open Font License 1.1 (openfontlicense.org)";
        }
        ScrollView sv = new ScrollView(this);
        sv.setDefaultFocusHighlightEnabled(false);
        TextView t = K.mono(this, text, 11, K.MUTED);
        K.lineHeight(t, 16);
        t.setPadding(K.dp(24), K.dp(8), K.dp(24), K.dp(8));
        t.setTextIsSelectable(true);
        sv.addView(t);
        new AlertDialog.Builder(this, R.style.Theme_Marquee_Dialog)
                .setTitle(title)
                .setView(sv)
                .setPositiveButton("Close", null)
                .show();
    }

    /** The app's own signing certificate, as people check it against the release notes. */
    /** Ask GitHub now; a newer release shows on Home with its Update button. */
    private void checkNow() {
        Notice.show(this, "Checking GitHub for a newer Marquee…", K.INFO);
        new Thread(() -> {
            Updates.Check r = Updates.check(getApplicationContext());
            if (r.release != null) {
                Updates.undismiss(getApplicationContext());
            }
            runOnUiThread(() -> {
                if (isFinishing()) {
                    return;
                }
                if (r.error != null) {
                    Notice.show(this, r.error, K.WARN);
                } else if (r.release != null) {
                    Notice.show(this, "Marquee " + r.release.version + " is out. Update it from Home.", K.OK);
                } else {
                    Notice.show(this, "This is the newest Marquee (" + BuildInfo.VERSION + ").", K.OK);
                }
            });
        }, "marquee-update-check").start();
    }

    private String certificate() {
        try {
            Signature[] sigs;
            if (Build.VERSION.SDK_INT >= 28) {
                PackageInfo p = getPackageManager().getPackageInfo(getPackageName(), PackageManager.GET_SIGNING_CERTIFICATES);
                sigs = p.signingInfo.getApkContentsSigners();
            } else {
                @SuppressWarnings("deprecation")
                PackageInfo p = getPackageManager().getPackageInfo(getPackageName(), PackageManager.GET_SIGNATURES);
                sigs = p.signatures;
            }
            byte[] d = MessageDigest.getInstance("SHA-256").digest(sigs[0].toByteArray());
            StringBuilder b = new StringBuilder();
            for (int i = 0; i < d.length; i++) {
                b.append(i > 0 ? ":" : "").append(String.format(Locale.US, "%02X", d[i]));
            }
            return b.toString();
        } catch (Exception e) {
            return "—";
        }
    }
}
