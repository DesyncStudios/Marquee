package app.marquee;

import android.content.Context;
import android.view.View;
import android.widget.RemoteViews;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.util.Locale;

/** Watching now, Mb/s, plays in 30 days and the drives: 2×1, 4×1, or a 2×2 grid. */
public class StatsWidget extends Widgets.Live {
    private static final Widgets.Size[] SIZES = {
            new Widgets.Size(100, 40, R.layout.widget_stats_s),
            new Widgets.Size(220, 40, R.layout.widget_stats),
            new Widgets.Size(140, 180, R.layout.widget_stats_l),
    };

    @Override
    protected Widgets.Size[] sizes() {
        return SIZES;
    }

    @Override
    protected JSONObject extra(Context app) throws IOException {
        return Api.get(app, "/api/storage/health");
    }

    /** A number in Geist Mono, drawn (launchers ignore app fonts in widgets). */
    private static void num(Context c, RemoteViews v, int id, String s, float sp, float maxW, int color) {
        v.setImageViewBitmap(id, Widgets.text(c, s, K.MONO, sp, color, maxW));
    }

    @Override
    protected void bind(Context c, RemoteViews v, int layout, JSONObject data, JSONObject health, String problem) {
        v.setOnClickPendingIntent(android.R.id.background, Widgets.openTab(c, MainActivity.HOME, 40));
        if (problem != null) {
            v.setViewVisibility(R.id.w_stats, View.GONE);
            v.setViewVisibility(R.id.w_status, View.VISIBLE);
            v.setTextViewText(R.id.w_status, problem);
            return;
        }
        v.setViewVisibility(R.id.w_stats, View.VISIBLE);
        v.setViewVisibility(R.id.w_status, View.GONE);
        JSONObject ov = data.optJSONObject("overview") == null ? new JSONObject() : data.optJSONObject("overview");
        JSONArray sessions = Api.array(data, "sessions");
        double mbps = 0;
        boolean playing = false;
        for (int i = 0; i < sessions.length(); i++) {
            JSONObject s = sessions.optJSONObject(i);
            if (s != null && !s.optBoolean("is_paused")) {
                playing = true;
                mbps += s.optDouble("bitrate_mbps", 0);
            }
        }
        boolean big = layout == R.layout.widget_stats_l;
        float sp = big ? 30 : 21, maxW = big ? 140 : 96;
        num(c, v, R.id.w_streams, Fmt.num(sessions.length()), sp, maxW, K.INK);
        v.setImageViewResource(R.id.w_live, playing ? R.drawable.dot_ok : R.drawable.dot_idle);
        num(c, v, R.id.w_mbps, String.format(Locale.US, "%.1f", mbps), sp, maxW, K.INK);
        num(c, v, R.id.w_plays, Fmt.num(ov.optLong("plays")), sp, maxW, K.INK);
        v.setTextViewText(R.id.w_server, Hub.get(c).serverName());
        String server = Hub.get(c).serverName();

        // the drives: the array's members in sync, or the drives' own verdict
        String value = "—", label = "drives", sev = "";
        int color = R.color.subtle;
        if (health != null) {
            JSONArray arrays = Api.array(health, "arrays"), drives = Api.array(health, "drives");
            sev = health.optString("severity");
            if (arrays.length() > 0) {
                JSONObject a = arrays.optJSONObject(0);
                value = a.optInt("active_disks") + "/" + a.optInt("raid_disks");
                String st = a.optString("status");
                label = "clean".equals(st) || "active".equals(st) ? "array in sync" : "array " + st;
            } else if (drives.length() > 0) {
                value = String.valueOf(drives.length());
                label = "crit".equals(sev) ? "drives failing" : "warn".equals(sev) ? "drives: a look" : "drives ok";
            }
            color = "crit".equals(sev) ? R.color.crit : "warn".equals(sev) ? R.color.warn : value.equals("—") ? R.color.subtle : R.color.ok;
        }
        num(c, v, R.id.w_drives, value, sp, maxW, K.INK);
        v.setTextViewText(R.id.w_drives_label, label);
        v.setTextColor(R.id.w_drives_label, c.getColor(color));
        v.setContentDescription(android.R.id.background, server + ": " + sessions.length() + " watching, "
                + String.format(Locale.US, "%.1f", mbps) + " megabits a second, " + ov.optLong("plays") + " plays in 30 days, drives " + label);
    }
}
