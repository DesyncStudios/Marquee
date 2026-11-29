package app.marquee;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.widget.Toast;

/** Runs a Quick Controls button. Invisible; only the "are you sure" dialog and a toast show. */
public class ActionActivity extends Activity {
    public static final String EXTRA_ACTION = "action";

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        String what = getIntent() == null ? null : getIntent().getStringExtra(EXTRA_ACTION);
        if (what == null) {
            finish();
            return;
        }
        switch (what) {
            case "scan":
                run("/api/jellyfin/scan", getString(R.string.act_scan_done));
                break;
            case "backup":
                run("/api/backup/run", getString(R.string.act_backup_done));
                break;
            case "restart":
                new AlertDialog.Builder(this, R.style.Theme_Marquee_Dialog)
                        .setTitle(R.string.act_restart_title)
                        .setMessage(R.string.act_restart_text)
                        .setPositiveButton(R.string.act_restart_go, (d, i) -> run("/api/jellyfin/restart", getString(R.string.act_restart_done)))
                        .setNegativeButton(android.R.string.cancel, (d, i) -> finish())
                        .setOnCancelListener(d -> finish())
                        .show();
                break;
            case "refresh":
                Widgets.refreshAll(this);
                toast(getString(R.string.act_refreshing));
                finish();
                break;
            default:
                finish();
        }
    }

    private void run(String path, String done) {
        if (!Prefs.configured(this)) {
            toast(getString(R.string.w_setup));
            finish();
            return;
        }
        toast(getString(R.string.act_working));
        new Thread(() -> {
            String msg = done;
            try {
                Api.post(this, path);
            } catch (Api.ApiException e) {
                // Marquee's own reason ("Jellyfin rejected the request: …") when it gave one
                String why = e.getMessage();
                msg = e.code == 401 ? getString(R.string.w_signin)
                        : why != null && !why.isEmpty() ? why : getString(R.string.w_error, e.code);
            } catch (Exception e) {
                msg = getString(R.string.w_offline);
            }
            final String m = msg;
            runOnUiThread(() -> {
                toast(m);
                finish();
            });
        }).start();
    }

    private void toast(String s) {
        Toast.makeText(getApplicationContext(), s, s.length() > 40 ? Toast.LENGTH_LONG : Toast.LENGTH_SHORT).show();
    }
}
