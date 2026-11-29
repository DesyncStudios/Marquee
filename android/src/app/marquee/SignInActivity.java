package app.marquee;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Insets;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Marquee asks for its password: sign in once and the app and widgets stay signed in for 30 days. */
public class SignInActivity extends Activity {
    private EditText password;
    private TextView error, go;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        K.init(this);
        Ui.edgeToEdgeWindow(this);
        ScrollView sv = new ScrollView(this);
        sv.setDefaultFocusHighlightEnabled(false);
        sv.setFillViewport(true);
        sv.setBackgroundColor(K.GROUND);
        LinearLayout c = K.col(this);
        c.setGravity(Gravity.CENTER_VERTICAL);
        c.setPadding(K.dp(24), K.dp(40), K.dp(24), K.dp(32));
        sv.addView(c);
        setContentView(sv);
        sv.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
                v.setPadding(0, i.top, 0, i.bottom);
            } else {
                v.setPadding(0, insets.getSystemWindowInsetTop(), 0, insets.getSystemWindowInsetBottom());
            }
            return insets;
        });

        LogoView logo = new LogoView(this, 14);
        c.addView(logo, K.lp(K.dp(48), K.dp(48)));
        String server = Hub.get(this).serverName();
        TextView title = K.text(this, "Sign in to " + ("Your server".equals(server) ? "Marquee" : server), 28, K.INK, K.SEMIBOLD);
        title.setLetterSpacing(-0.03f);
        title.setAccessibilityHeading(true);
        c.addView(title, K.margins(K.lp(K.MATCH, K.WRAP), 0, 28, 0, 0));
        TextView lead = K.text(this, "Marquee asks for its password before it shows your server. Once is enough: this phone and its widgets stay signed in for 30 days.",
                15, K.MUTED, K.REGULAR);
        K.lineHeight(lead, 22);
        c.addView(lead, K.margins(K.lp(K.MATCH, K.WRAP), 0, 10, 0, 0));
        password = K.field(this, "Password", false);
        password.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        password.setTypeface(K.REGULAR);
        password.setImeOptions(EditorInfo.IME_ACTION_GO);
        password.setAutofillHints(View.AUTOFILL_HINT_PASSWORD);
        password.setOnEditorActionListener((v, id, ev) -> {
            signIn();
            return true;
        });
        c.addView(K.labelled(this, "Marquee's password", password), K.margins(K.lp(K.MATCH, K.WRAP), 0, 28, 0, 0));
        go = K.button(this, "Sign in", K.PRIMARY, 0);
        go.setOnClickListener(v -> signIn());
        c.addView(go, K.margins(K.lp(K.MATCH, K.dp(50)), 0, 20, 0, 0));
        error = K.text(this, "", 14, K.CRIT, K.REGULAR);
        K.lineHeight(error, 20);
        error.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        c.addView(error, K.margins(K.lp(K.MATCH, K.WRAP), 0, 14, 0, 0));
        TextView change = K.button(this, "Use a different address", K.QUIET, 0);
        change.setTextColor(K.SIGNAL);
        change.setOnClickListener(v -> startActivity(new Intent(this, SetupActivity.class)));
        c.addView(change, K.margins(K.lp(K.WRAP, K.dp(44)), -12, 8, 0, 0));
        TextView addr = K.mono(this, Prefs.baseUrl(this), 12, K.SUBTLE);
        c.addView(addr, K.margins(K.lp(K.WRAP, K.WRAP), 0, 4, 0, 0));
    }

    private void signIn() {
        final String pw = password.getText().toString();
        if (pw.isEmpty()) {
            error.setText("Enter the password first.");
            return;
        }
        go.setEnabled(false);
        go.setText("Signing in…");
        error.setText("");
        new Thread(() -> {
            String err = null;
            try {
                Api.login(this, pw);
            } catch (Api.ApiException e) {
                err = e.code == 401 ? "That isn't Marquee's password. Try again." : e.getMessage();
            } catch (Exception e) {
                err = "Can't reach Marquee at " + Prefs.baseUrl(this) + ".";
            }
            final String m = err;
            runOnUiThread(() -> {
                go.setEnabled(true);
                go.setText("Sign in");
                if (m != null) {
                    error.setText(m);
                    return;
                }
                Hub h = Hub.get(this);
                h.needsSignIn = false;
                h.refreshAll(null);
                Widgets.refreshAll(this);
                if (getCallingActivity() != null) {
                    // asked by a console page: back to that page, signed in
                    setResult(RESULT_OK);
                } else {
                    startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
                }
                finish();
            });
        }, "marquee-signin").start();
    }
}
