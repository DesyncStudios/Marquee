package app.marquee;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;

/**
 * First start (and "Change address"): where is Marquee? Checks the address
 * really is a Marquee before saving it.
 */
public class SetupActivity extends Activity {
    private EditText address, key;
    private TextView result;
    private Button connect;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        setContentView(R.layout.activity_setup);
        Ui.edgeToEdge(this, findViewById(R.id.root));
        address = findViewById(R.id.address);
        key = findViewById(R.id.key);
        result = findViewById(R.id.result);
        connect = findViewById(R.id.connect);
        address.setText(Prefs.baseUrl(this));
        key.setText(Prefs.key(this));
        if (!Prefs.key(this).isEmpty()) {
            findViewById(R.id.key_box).setVisibility(View.VISIBLE);
            findViewById(R.id.key_toggle).setVisibility(View.GONE);
        }
        findViewById(R.id.key_toggle).setOnClickListener(v -> {
            findViewById(R.id.key_box).setVisibility(View.VISIBLE);
            v.setVisibility(View.GONE);
            key.requestFocus();
        });
        connect.setOnClickListener(v -> tryConnect());
        address.setOnEditorActionListener((v, actionId, event) -> {
            if (actionId == EditorInfo.IME_ACTION_GO
                    || (event != null && event.getKeyCode() == KeyEvent.KEYCODE_ENTER && event.getAction() == KeyEvent.ACTION_DOWN)) {
                tryConnect();
                return true;
            }
            return false;
        });
    }

    private void tryConnect() {
        final String url = Prefs.normalize(address.getText().toString());
        final String k = key.getText().toString().trim();
        if (url.isEmpty()) {
            show(getString(R.string.setup_need_address), true);
            return;
        }
        connect.setEnabled(false);
        show(getString(R.string.setup_checking), false);
        new Thread(() -> {
            Api.Check problem = Api.check(this, url);
            String why = problem == null ? null : problem.reason;
            boolean hint = problem == null || problem.addHint;
            boolean old = false, newer = false;
            if (why == null) {
                // the app's console needs Marquee's console API at a level it knows (the same rule as the Windows app)
                try {
                    org.json.JSONObject id = Api.identity(this, url);
                    old = Api.tooOld(id);
                    newer = Api.newer(id);
                } catch (java.io.IOException e) {
                    why = "Nothing answered at " + url + ".";
                }
            }
            final String reason = why;
            final boolean tooOld = old, isNewer = newer, addHint = hint;
            runOnUiThread(() -> {
                connect.setEnabled(true);
                if (reason != null) {
                    show(addHint ? reason + " " + getString(R.string.setup_hint_where) : reason, true);
                    return;
                }
                if (tooOld) {
                    show(getString(R.string.setup_too_old), true);
                    return;
                }
                if (isNewer) {
                    android.widget.Toast.makeText(getApplicationContext(), R.string.setup_newer, android.widget.Toast.LENGTH_LONG).show();
                }
                if (!url.equals(Prefs.baseUrl(this))) {
                    Hub.get(this).clear(); // another server: forget the last one's data
                }
                Prefs.save(this, url, k);
                Widgets.refreshAll(this);
                Intent i = new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(i);
                finish();
            });
        }).start();
    }

    private void show(String text, boolean bad) {
        result.setText(text);
        result.setTextColor(getColor(bad ? R.color.crit : R.color.muted));
        result.setVisibility(View.VISIBLE);
    }
}
