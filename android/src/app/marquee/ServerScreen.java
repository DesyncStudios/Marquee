package app.marquee;

import android.app.AlertDialog;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** Server: drive and array health, storage, services, the controls (scan, back up, restart) and alerts. */
final class ServerScreen extends Screen {
    private TextView sub, verdict;
    private LinearLayout drives, storage, services, alerts, discordRow;
    private TextView scanNote, backupNote, restartNote;
    private String healthShape = "";

    ServerScreen(MainActivity a) {
        super(a);
    }

    @Override
    View build() {
        RefreshScroll s = page();
        sub = K.mono(a, "", 12, K.SUBTLE);
        col.addView(header("Server", sub));
        verdict = K.text(a, "", 22, K.DIM, K.MEDIUM);
        verdict.setLetterSpacing(-0.025f);
        K.lineHeight(verdict, 28);
        col.addView(verdict, gutter(20));

        drives = K.col(a);
        col.addView(drives, gutter(30));

        LinearLayout st = K.col(a);
        st.addView(K.section(a, "02", "Storage", null, null));
        storage = K.col(a);
        st.addView(storage);
        col.addView(st, gutter(30));

        LinearLayout sv = K.col(a);
        sv.addView(K.section(a, "03", "Services", null, null));
        services = K.col(a);
        sv.addView(services);
        discordRow = K.col(a);
        sv.addView(discordRow);
        col.addView(sv, gutter(30));

        LinearLayout ct = K.col(a);
        ct.addView(K.section(a, "04", "Controls", null, null));
        scanNote = K.text(a, "Jellyfin looks for new files", 13, K.SUBTLE, K.REGULAR);
        TextView scan = K.button(a, "Scan", K.SECONDARY, 0);
        scan.setTextSize(13);
        scan.setOnClickListener(v -> run(scan, scanNote, "/api/jellyfin/scan", "Library scan started", "Jellyfin looks for new files"));
        ct.addView(control(R.drawable.i_scan, K.MUTED, "Scan libraries", scanNote, scan));
        ct.addView(K.hairline(a));
        backupNote = K.text(a, "Saves Marquee's settings and history", 13, K.SUBTLE, K.REGULAR);
        TextView bk = K.button(a, "Back up", K.SECONDARY, 0);
        bk.setTextSize(13);
        bk.setOnClickListener(v -> run(bk, backupNote, "/api/backup/run", "Backup started", null));
        ct.addView(control(R.drawable.i_backup, K.MUTED, "Back up Marquee", backupNote, bk));
        ct.addView(K.hairline(a));
        restartNote = K.text(a, "", 13, K.SUBTLE, K.REGULAR);
        final HoldButton rs = new HoldButton(a, "Hold to restart");
        rs.setOnHeld(this::restart, () -> Notice.show(a, "Keep holding to restart Jellyfin", K.WARN, 61), () -> new AlertDialog.Builder(a, R.style.Theme_Marquee_Dialog)
                .setTitle("Restart Jellyfin?")
                .setMessage("Anyone watching is cut off for about a minute while it restarts.")
                .setPositiveButton("Restart", (d, w) -> restart())
                .setNegativeButton(android.R.string.cancel, null)
                .show());
        ct.addView(control(R.drawable.i_restart, K.CRIT, "Restart Jellyfin", restartNote, rs));
        ct.addView(K.hairline(a));
        col.addView(ct, gutter(30));

        LinearLayout al = K.col(a);
        al.addView(K.section(a, "05", "Alerts", "Drive settings", v -> WebActivity.open(a, "/settings", "Settings")));
        alerts = K.col(a);
        al.addView(alerts);
        col.addView(al, gutter(30));

        bind();
        return s;
    }

    private LinearLayout control(int icon, int iconColor, String title, TextView note, View button) {
        LinearLayout r = K.row(a);
        r.setPadding(0, K.dp(14), 0, K.dp(14));
        r.addView(K.icon(a, icon, 22, iconColor));
        LinearLayout t = K.col(a);
        t.addView(K.text(a, title, 15, K.INK, K.SEMIBOLD));
        K.lineHeight(note, 18);
        t.addView(note, K.margins(K.lp(K.MATCH, K.WRAP), 0, 3, 0, 0));
        r.addView(t, K.margins(K.lp(0, K.WRAP, 1f), 14, 0, 10, 0));
        r.addView(button, K.lp(K.WRAP, K.dp(40)));
        return r;
    }

    private void run(final TextView button, final TextView note, String path, final String done, final String reset) {
        button.setEnabled(false);
        button.setAlpha(0.45f);
        hub.act(() -> Api.post(a, path, new JSONObject()), err -> {
            button.setEnabled(true);
            button.setAlpha(1f);
            note.setText(err == null ? done : err);
            note.setTextColor(err == null ? K.OK : K.CRIT);
            Notice.show(a, err == null ? done : err, err == null ? K.OK : K.CRIT, 61);
            note.postDelayed(() -> {
                if (reset != null) {
                    note.setText(reset);
                }
                note.setTextColor(K.SUBTLE);
                if (reset == null) {
                    hub.refreshHealth();
                }
            }, 6000);
        });
    }

    private void restart() {
        restartNote.setText("Restarting…");
        hub.act(() -> Api.post(a, "/api/jellyfin/restart", new JSONObject()), err -> {
            restartNote.setText(err == null ? "Jellyfin is restarting" : err);
            restartNote.setTextColor(err == null ? K.OK : K.CRIT);
            Notice.show(a, err == null ? "Jellyfin is restarting. It's back in about a minute." : err, err == null ? K.OK : K.CRIT, 61);
            restartNote.postDelayed(this::bindRestartNote, 8000);
        });
    }

    private void bindRestartNote() {
        restartNote.setTextColor(K.SUBTLE);
        int n = hub.sessions.size();
        restartNote.setText(n == 0 ? "Nobody is watching right now" : "Stops " + Fmt.plural(n, "stream", "streams") + " for about a minute");
    }

    @Override
    void onShow() {
        hub.refreshHealth();
    }

    @Override
    public void onHub(int what) {
        if ((what & (Hub.HEALTH | Hub.SERVICES | Hub.SESSIONS | Hub.DISCORD | Hub.STATE)) != 0) {
            bind();
        }
    }

    private void bind() {
        JSONObject h = hub.health;
        String platform = h == null ? "" : Fmt.str(h, "platform");
        String when = h == null ? "" : Fmt.first(Fmt.str(h, "last_run"), Fmt.str(h, "updated_at"));
        sub.setText((when.isEmpty() ? "checking…" : "checked " + Fmt.ago(when)) + (platform.isEmpty() ? "" : " · " + cap(platform)));
        bindVerdict(h);
        String shape = h == null ? "" : h.toString().hashCode() + "";
        if (!shape.equals(healthShape)) {
            healthShape = shape;
            bindDrives(h);
            bindStorage(h);
            bindAlerts(h);
        }
        bindServices();
        bindRestartNote();
        String last = hub.backup == null ? "" : Fmt.str(hub.backup, "last_run");
        int kept = hub.backup == null ? 0 : Api.array(hub.backup, "files").length();
        if (backupNote.getCurrentTextColor() == K.SUBTLE) {
            backupNote.setText(last.isEmpty() ? "Saves Marquee's settings and history"
                    : "Last " + Fmt.ago(last) + (kept > 0 ? " · " + Fmt.plural(kept, "backup", "backups") + " kept" : ""));
        }
    }

    private static String cap(String s) {
        return s.isEmpty() ? s : Character.toUpperCase(s.charAt(0)) + s.substring(1);
    }

    private void bindVerdict(JSONObject h) {
        if (h == null) {
            verdict.setText(K.verdict("Checking the drives…", "", K.INK));
            return;
        }
        String sev = h.optString("severity");
        JSONArray arrays = Api.array(h, "arrays"), dr = Api.array(h, "drives");
        double max = h.isNull("max_temp_c") ? -1 : h.optDouble("max_temp_c", -1);
        String temp = max > 0 ? "the warmest drive is at " + Math.round(max) + "°C" : "";
        if ("crit".equals(sev) || "warn".equals(sev)) {
            verdict.setText(K.verdict("crit".equals(sev) ? "A drive needs you now." : "A drive needs a look.", h.optString("summary"),
                    "crit".equals(sev) ? K.CRIT : K.WARN));
        } else if (arrays.length() > 0) {
            JSONObject ar = arrays.optJSONObject(0);
            verdict.setText(K.verdict("The drives are fine.", "Array " + ar.optString("name") + " is in sync"
                    + (temp.isEmpty() ? "." : " and " + temp + "."), K.INK));
        } else if (dr.length() > 0) {
            verdict.setText(K.verdict("The drives are fine.", Fmt.plural(dr.length(), "drive", "drives") + " report healthy"
                    + (temp.isEmpty() ? "." : "; " + temp + "."), K.INK));
        } else {
            verdict.setText(K.verdict("No drives to watch yet.", "On a Linux server Marquee reads RAID arrays by itself; Settings → Drives explains how.", K.INK));
        }
    }

    private void bindDrives(JSONObject h) {
        drives.removeAllViews();
        JSONArray arrays = h == null ? new JSONArray() : Api.array(h, "arrays");
        JSONArray dr = h == null ? new JSONArray() : Api.array(h, "drives");
        if (arrays.length() == 0) {
            drives.addView(K.section(a, "01", "Drives", dr.length() > 0 ? Fmt.plural(dr.length(), "drive", "drives") : null, null));
            if (dr.length() == 0) {
                drives.addView(empty(a, R.drawable.i_drive, "No drives found", "Marquee shows each drive's health and temperature here once it can read them."));
                return;
            }
            drives.addView(bays(dr, null), K.margins(K.lp(K.MATCH, K.WRAP), 0, 14, 0, 0));
            return;
        }
        for (int i = 0; i < arrays.length(); i++) {
            JSONObject ar = arrays.optJSONObject(i);
            if (ar == null) {
                continue;
            }
            String idx = String.format(java.util.Locale.US, "%02d", 1);
            drives.addView(K.section(a, idx, "Array " + ar.optString("name"),
                    ar.optString("level").toUpperCase() + " · " + ar.optString("size_h"), null), i == 0 ? K.lp(K.MATCH, K.WRAP)
                    : K.margins(K.lp(K.MATCH, K.WRAP), 0, 24, 0, 0));
            String sev = ar.optString("severity");
            int col = "crit".equals(sev) ? K.CRIT : "warn".equals(sev) ? K.WARN : "info".equals(sev) ? K.INFO : K.OK;
            String status = ar.optString("status");
            String word = ("clean".equals(status) || "active".equals(status) ? "In sync" : cap(status))
                    + " · " + ar.optInt("active_disks") + " of " + ar.optInt("raid_disks") + " drives";
            TextView w = K.text(a, word, 14, col, K.MEDIUM);
            android.graphics.drawable.Drawable ic = a.getDrawable("crit".equals(sev) || "warn".equals(sev) ? R.drawable.i_alert : R.drawable.i_check).mutate();
            ic.setTint(col);
            ic.setBounds(0, 0, K.dp(16), K.dp(16));
            w.setCompoundDrawables(ic, null, null, null);
            w.setCompoundDrawablePadding(K.dp(8));
            drives.addView(w, K.margins(K.lp(K.MATCH, K.WRAP), 0, 10, 0, 0));
            List<JSONObject> members = new ArrayList<>();
            for (int k = 0; k < dr.length(); k++) {
                JSONObject d = dr.optJSONObject(k);
                JSONArray mem = d == null ? null : d.optJSONArray("arrays");
                if (mem == null) {
                    continue;
                }
                for (int m = 0; m < mem.length(); m++) {
                    if (ar.optString("name").equals(mem.optJSONObject(m).optString("array"))) {
                        members.add(d);
                        break;
                    }
                }
            }
            JSONArray ma = new JSONArray(members);
            drives.addView(bays(ma, ar.optString("name")), K.margins(K.lp(K.MATCH, K.WRAP), 0, 14, 0, 0));
            if (!ar.isNull("sync_percent")) {
                double pct = ar.optDouble("sync_percent", 0);
                LinearLayout sync = K.col(a);
                FrameLayout track = new FrameLayout(a);
                track.setBackground(K.fill(K.LINE, 2));
                View fill = new View(a);
                fill.setBackground(K.fill(K.WARN, 2));
                fill.setPivotX(0);
                fill.setScaleX((float) (pct / 100));
                track.addView(fill, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));
                sync.addView(track, K.lp(K.MATCH, K.dp(4)));
                LinearLayout m = K.row(a);
                m.addView(K.mono(a, Fmt.first(ar.optString("sync_label"), "Sync") + " " + Math.round(pct) + "%", 12, K.MUTED), K.lp(0, K.WRAP, 1f));
                m.addView(K.mono(a, ar.optString("eta_h").isEmpty() ? "" : "ETA " + ar.optString("eta_h"), 12, K.SUBTLE));
                sync.addView(m, K.margins(K.lp(K.MATCH, K.WRAP), 0, 8, 0, 0));
                drives.addView(sync, K.margins(K.lp(K.MATCH, K.WRAP), 0, 16, 0, 0));
            }
        }
    }

    private DriveBays bays(JSONArray dr, String array) {
        List<DriveBays.Bay> list = new ArrayList<>();
        for (int i = 0; i < dr.length(); i++) {
            JSONObject d = dr.optJSONObject(i);
            if (d == null) {
                continue;
            }
            double t = d.isNull("temp_c") ? -1 : d.optDouble("temp_c", -1);
            boolean faulty = d.optBoolean("faulty");
            if (array != null) {
                JSONArray mem = d.optJSONArray("arrays");
                for (int m = 0; mem != null && m < mem.length(); m++) {
                    JSONObject mm = mem.optJSONObject(m);
                    if (array.equals(mm.optString("array")) && mm.optBoolean("faulty")) {
                        faulty = true;
                    }
                }
            }
            String health = d.optString("health");
            int col = faulty || "Unhealthy".equals(health) ? K.CRIT : "Warning".equals(health) || t >= 50 ? K.WARN : K.OK;
            String label = t > 0 ? Math.round(t) + "°C" : faulty ? "faulty" : Fmt.first(d.optString("size_h"), "—");
            // no temperature: an empty bay with its status line, not a made-up level
            list.add(new DriveBays.Bay(d.optString("name"), label, t > 0 ? (float) ((t - 20) / 40) : 0f, col));
        }
        DriveBays b = new DriveBays(a);
        b.set(list);
        return b;
    }

    private void bindStorage(JSONObject h) {
        storage.removeAllViews();
        JSONObject s = h == null ? null : h.optJSONObject("storage");
        JSONArray paths = s == null ? new JSONArray() : Api.array(s, "paths");
        int warnAt = 90;
        JSONObject set = h == null ? null : h.optJSONObject("settings");
        if (set != null) {
            warnAt = set.optInt("health_space_warn", 90);
        }
        int shown = 0;
        for (int i = 0; i < paths.length(); i++) {
            JSONObject p = paths.optJSONObject(i);
            if (p == null || !p.optBoolean("available")) {
                continue;
            }
            shown++;
            LinearLayout r = K.col(a);
            r.setPadding(0, K.dp(14), 0, K.dp(14));
            LinearLayout top = K.row(a);
            TextView name = K.text(a, Fmt.first(p.optString("label"), p.optString("path")), 14, K.INK, K.SEMIBOLD);
            K.one(name);
            top.addView(name, K.lp(0, K.WRAP, 1f));
            top.addView(K.mono(a, p.optString("free_h") + " free of " + p.optString("total_h"), 12, K.MUTED));
            r.addView(top);
            int pct = p.optInt("percent");
            FrameLayout track = new FrameLayout(a);
            track.setBackground(K.fill(K.LINE, 2));
            View fill = new View(a);
            fill.setBackground(K.fill(pct >= warnAt ? K.WARN : K.SIGNAL, 2));
            fill.setPivotX(0);
            fill.setScaleX(Math.max(0.01f, Math.min(1f, pct / 100f)));
            track.addView(fill, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));
            r.addView(track, K.margins(K.lp(K.MATCH, K.dp(4)), 0, 10, 0, 0));
            r.setContentDescription(name.getText() + ": " + pct + "% full, " + p.optString("free_h") + " free");
            storage.addView(r);
            storage.addView(K.hairline(a));
        }
        if (shown == 0) {
            TextView t = K.text(a, "No storage paths set. Add them in Settings → Drives to watch free space.", 13, K.SUBTLE, K.REGULAR);
            K.lineHeight(t, 18);
            storage.addView(t, K.margins(K.lp(K.MATCH, K.WRAP), 0, 10, 0, 0));
        }
    }

    private void bindServices() {
        services.removeAllViews();
        JSONObject hz = hub.hz;
        String jf = hz == null ? "" : Fmt.str(hz, "jellyfin_state");
        if (jf.isEmpty() && hub.dash != null) {
            // Marquee hasn't rated Jellyfin yet, but the dashboard's own fetch says how it went
            JSONObject diag = hub.dash.optJSONObject("diagnostics");
            if (diag != null && diag.optBoolean("authed")) {
                jf = "ok";
            } else if (diag != null && !Fmt.str(diag, "jellyfin_error").isEmpty()) {
                jf = Fmt.str(diag, "jellyfin_error").contains("Unauthorized") ? "bad_key" : "offline";
            }
        }
        String ver = hub.jellyfinVersion();
        service("Jellyfin" + (ver.isEmpty() ? "" : " " + ver),
                "ok".equals(jf) ? "Online" : "offline".equals(jf) ? "Offline" : "bad_key".equals(jf) ? "Key rejected" : hz == null ? "Checking" : "Connecting",
                "ok".equals(jf) ? K.OK : "offline".equals(jf) || "bad_key".equals(jf) ? K.CRIT : K.SUBTLE);
        String live = hz == null ? "" : Fmt.str(hz, "live");
        service("Live feed", "websocket".equals(live) ? "Websocket" : "polling".equals(live) ? "Polling" : "Off",
                "websocket".equals(live) ? K.OK : "polling".equals(live) ? K.MUTED : K.SUBTLE);
        if (hz != null && hz.optBoolean("seerr_configured")) {
            service("Seerr", hub.seerrPending > 0 ? Fmt.plural(hub.seerrPending, "request", "requests") + " waiting" : "Connected",
                    hub.seerrPending > 0 ? K.INFO : K.OK);
        }
        // the Discord bot: one tap to its tab
        discordRow.removeAllViews();
        JSONObject d = hub.discord;
        boolean ready = d != null ? d.optBoolean("ready") : hz != null && hz.optBoolean("bot_ready");
        LinearLayout r = K.row(a);
        r.setMinimumHeight(K.dp(52));
        r.addView(K.text(a, "Your Discord bot", 14, K.INK, K.REGULAR), K.lp(0, K.WRAP, 1f));
        int col = ready ? K.OK : K.CRIT;
        r.addView(K.dot(a, col, 6, false), K.margins(K.lp(K.dp(6), K.dp(6)), 0, 0, 7, 0));
        r.addView(K.text(a, ready ? "Online" : "Offline", 13, col, K.REGULAR));
        r.addView(K.icon(a, R.drawable.i_chevron, 16, K.FAINT), K.margins(K.lp(K.dp(16), K.dp(16)), 8, 0, 0, 0));
        r.setContentDescription("Your Discord bot, " + (ready ? "online" : "offline") + ". Opens the Discord tab.");
        r.setOnClickListener(v -> a.show(MainActivity.DISCORD));
        K.ripple(r);
        discordRow.addView(r);
        discordRow.addView(K.hairline(a));
    }

    private void service(String name, String state, int color) {
        LinearLayout r = K.row(a);
        r.setMinimumHeight(K.dp(48));
        r.addView(K.text(a, name, 14, K.INK, K.REGULAR), K.lp(0, K.WRAP, 1f));
        r.addView(K.dot(a, color, 6, false), K.margins(K.lp(K.dp(6), K.dp(6)), 0, 0, 7, 0));
        r.addView(K.text(a, state, 13, color, K.REGULAR));
        r.setContentDescription(name + ": " + state);
        r.setFocusable(true);
        services.addView(r);
        services.addView(K.hairline(a));
    }

    private void bindAlerts(JSONObject h) {
        alerts.removeAllViews();
        JSONArray al = h == null ? new JSONArray() : Api.array(h, "alerts");
        if (al.length() == 0) {
            TextView t = K.text(a, "No alerts. Drive problems show up here and in Discord the moment they happen.", 13, K.SUBTLE, K.REGULAR);
            K.lineHeight(t, 18);
            alerts.addView(t, K.margins(K.lp(K.MATCH, K.WRAP), 0, 10, 0, 0));
            return;
        }
        for (int i = 0; i < al.length() && i < 6; i++) {
            JSONObject x = al.optJSONObject(i);
            if (x == null) {
                continue;
            }
            LinearLayout r = K.row(a);
            r.setGravity(Gravity.TOP);
            r.setPadding(0, K.dp(8), 0, K.dp(8));
            r.addView(K.mono(a, Fmt.stamp(a, Fmt.str(x, "at")), 12, K.SUBTLE), K.lp(K.dp(96), K.WRAP));
            String sev = x.optString("severity");
            int col = "crit".equals(sev) ? K.CRIT : "warn".equals(sev) ? K.WARN : "info".equals(sev) ? K.INFO : K.OK;
            r.addView(K.dot(a, col, 6, false), K.margins(K.lp(K.dp(6), K.dp(6)), 0, 6, 10, 0));
            TextView t = K.mono(a, x.optString("title"), 12, K.ON_ART);
            K.lineHeight(t, 18);
            r.addView(t, K.lp(0, K.WRAP, 1f));
            r.setContentDescription(Fmt.stamp(a, Fmt.str(x, "at")) + ": " + x.optString("title") + ". " + x.optString("text"));
            alerts.addView(r);
        }
    }
}
