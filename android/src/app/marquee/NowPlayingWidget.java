package app.marquee;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.os.Build;
import android.os.SystemClock;
import android.view.View;
import android.widget.RemoteViews;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.ZonedDateTime;

/**
 * What's playing, the way Home shows it: the backdrop, the poster, the title in
 * Instrument Serif, who and when it ends, and a play-head along the bottom edge
 * that turns grey when paused. With nobody watching: the newest addition.
 */
public class NowPlayingWidget extends Widgets.Live {
    private static final Widgets.Size[] SIZES = {
            new Widgets.Size(100, 40, R.layout.widget_nowplaying_s),
            new Widgets.Size(200, 150, R.layout.widget_nowplaying),
            new Widgets.Size(220, 300, R.layout.widget_nowplaying_l),
    };

    @Override
    protected Widgets.Size[] sizes() {
        return SIZES;
    }

    @Override
    protected void bind(Context c, RemoteViews v, int layout, JSONObject data, JSONObject extra, String problem) {
        boolean small = layout == R.layout.widget_nowplaying_s;
        JSONArray sessions = problem == null ? Api.array(data, "sessions") : new JSONArray();
        v.setViewVisibility(R.id.w_other1, View.GONE);
        v.setViewVisibility(R.id.w_other2, View.GONE);
        if (problem != null) {
            v.setImageViewResource(R.id.w_dot, R.drawable.dot_idle);
            v.setTextViewText(R.id.w_state, "MARQUEE");
            title(c, v, layout, problem);
            v.setTextViewText(R.id.w_sub, "");
            v.setTextViewText(R.id.w_user, "");
            v.setViewVisibility(R.id.w_more, View.GONE);
            v.setViewVisibility(R.id.w_progress, View.GONE);
            v.setViewVisibility(R.id.w_progress_paused, View.GONE);
            v.setImageViewResource(R.id.w_poster, R.drawable.poster_placeholder);
            v.setImageViewBitmap(R.id.w_art, null);
            return;
        }
        if (sessions.length() == 0) {
            idle(c, v, layout, data, small);
            return;
        }
        JSONObject s = null;
        for (int i = 0; i < sessions.length() && s == null; i++) {
            JSONObject x = sessions.optJSONObject(i);
            if (x != null && !x.optBoolean("is_paused")) {
                s = x;
            }
        }
        if (s == null) {
            s = sessions.optJSONObject(0);
        }
        boolean paused = s.optBoolean("is_paused");
        String title = Fmt.first(s.optString("show"), s.optString("title"), s.optString("display_title"));
        v.setImageViewResource(R.id.w_dot, paused ? R.drawable.dot_idle : R.drawable.dot_ok);
        v.setTextViewText(R.id.w_state, paused ? "PAUSED" : "NOW PLAYING");
        title(c, v, layout, title);
        v.setTextViewText(R.id.w_sub, s.optString("subtitle"));
        double rem = Fmt.clock(s.optString("remaining_h"));
        String when = paused ? "paused" : rem > 0 ? "ends " + Fmt.time(c, ZonedDateTime.now().plusSeconds((long) rem)) : "";
        String who = s.optString("user") + (when.isEmpty() ? "" : " · " + when);
        if (small && !s.optString("subtitle").isEmpty() && "Episode".equals(s.optString("type"))) {
            who = s.optString("se").isEmpty() ? who : s.optString("se").replaceAll("S0?(\\d+)E0?(\\d+)", "S$1 E$2") + " · " + who;
        }
        v.setTextViewText(R.id.w_user, who);
        int more = sessions.length() - 1;
        v.setViewVisibility(R.id.w_more, more > 0 ? View.VISIBLE : View.GONE);
        v.setTextViewText(R.id.w_more, "+" + more);
        int pct = (int) Math.round(10 * Math.max(0, Math.min(100, s.optDouble("percent", 0))));
        double runtime = Fmt.clock(s.optString("runtime_h"));
        if (runtime > 0) {
            pct = (int) Math.round(1000 * Math.max(0, Math.min(1, Fmt.clock(s.optString("position_h")) / runtime)));
        }
        v.setViewVisibility(R.id.w_progress, paused ? View.GONE : View.VISIBLE);
        v.setViewVisibility(R.id.w_progress_paused, paused ? View.VISIBLE : View.GONE);
        v.setProgressBar(paused ? R.id.w_progress_paused : R.id.w_progress, 1000, pct, false);
        // the others, on the big one
        int shown = 0;
        for (int i = 0; i < sessions.length() && shown < 2; i++) {
            JSONObject o = sessions.optJSONObject(i);
            if (o == null || o == s) {
                continue;
            }
            int id = shown == 0 ? R.id.w_other1 : R.id.w_other2;
            v.setViewVisibility(id, View.VISIBLE);
            v.setTextViewText(id, o.optString("user") + " · " + Fmt.first(o.optString("show"), o.optString("title"))
                    + (o.optBoolean("is_paused") ? " · paused" : ""));
            shown++;
        }
        v.setOnClickPendingIntent(android.R.id.background, Widgets.openTab(c, MainActivity.LIVE, 21));
        v.setContentDescription(android.R.id.background, (paused ? "Paused: " : "Now playing: ") + title + ". "
                + s.optString("subtitle") + ". " + who + (more > 0 ? ". " + more + " more watching" : "") + ". Opens Live.");
        Bitmap poster = Api.poster(c, s.optString("poster"), small ? 120 : 200);
        if (poster != null) {
            v.setImageViewBitmap(R.id.w_poster, poster);
        } else {
            v.setImageViewResource(R.id.w_poster, R.drawable.poster_placeholder);
        }
        art(c, v, small, Fmt.first(s.optString("backdrop"), s.optString("poster")), 255);
    }

    /** The title: plain text on the small strip, Instrument Serif (drawn) on the others. */
    private static void title(Context c, RemoteViews v, int layout, String text) {
        if (layout == R.layout.widget_nowplaying_s) {
            v.setTextViewText(R.id.w_title, text);
            return;
        }
        boolean large = layout == R.layout.widget_nowplaying_l;
        v.setImageViewBitmap(R.id.w_title_img, Widgets.text(c, text, K.SERIF, large ? 34 : 30, K.INK, large ? 250 : 220));
        v.setContentDescription(R.id.w_title_img, text);
    }

    /** Nobody watching: the newest addition, dimmed, with a way into it. */
    private void idle(Context c, RemoteViews v, int layout, JSONObject data, boolean small) {
        JSONArray rec = Api.array(data, "recently_added");
        JSONObject r = rec.length() > 0 ? rec.optJSONObject(0) : null;
        v.setImageViewResource(R.id.w_dot, R.drawable.dot_idle);
        v.setTextViewText(R.id.w_state, "NOBODY WATCHING");
        v.setViewVisibility(R.id.w_more, View.GONE);
        v.setViewVisibility(R.id.w_progress, View.GONE);
        v.setViewVisibility(R.id.w_progress_paused, View.GONE);
        if (r == null) {
            title(c, v, layout, "All quiet");
            v.setTextViewText(R.id.w_sub, "");
            v.setTextViewText(R.id.w_user, "Updated " + Fmt.time(c, ZonedDateTime.now()));
            v.setImageViewResource(R.id.w_poster, R.drawable.poster_placeholder);
            v.setImageViewBitmap(R.id.w_art, null);
            return;
        }
        title(c, v, layout, r.optString("name"));
        v.setTextViewText(R.id.w_sub, "Newest · " + Fmt.kind(r.optString("type")) + " · added " + Fmt.added(r.optString("added")));
        v.setTextViewText(R.id.w_user, small ? "Newest · added " + Fmt.added(r.optString("added")) : "Updated " + Fmt.time(c, ZonedDateTime.now()));
        Bitmap poster = Api.poster(c, r.optString("poster"), small ? 120 : 200);
        if (poster != null) {
            v.setImageViewBitmap(R.id.w_poster, poster);
        }
        art(c, v, small, Fmt.first(r.optString("backdrop"), r.optString("poster")), 120);
        v.setOnClickPendingIntent(android.R.id.background, Widgets.openApp(c, "/item/" + r.optString("id"), 22));
        v.setContentDescription(android.R.id.background, "Nobody is watching. Newest: " + r.optString("name") + ".");
    }

    private void art(Context c, RemoteViews v, boolean small, String url, int alpha) {
        // Android 12+ clips the art to the widget's corners; older launchers would show square corners
        if (small || Build.VERSION.SDK_INT < 31) {
            v.setViewVisibility(R.id.w_art, View.GONE);
            v.setViewVisibility(R.id.w_scrim, View.GONE);
            return;
        }
        Bitmap b = Images.get(c, url, 640);
        if (b == null) {
            v.setViewVisibility(R.id.w_art, View.GONE);
            return;
        }
        v.setViewVisibility(R.id.w_art, View.VISIBLE);
        v.setViewVisibility(R.id.w_scrim, View.VISIBLE);
        v.setImageViewBitmap(R.id.w_art, b);
        v.setInt(R.id.w_art, "setImageAlpha", alpha);
    }

    /** While someone watches, look again in a few minutes so the play-head keeps up. */
    @Override
    protected void after(Context c, JSONObject data) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        PendingIntent pi = PendingIntent.getBroadcast(c, 77, new Intent(c, NowPlayingWidget.class).setAction(Widgets.ACTION_REFRESH), Widgets.FLAGS);
        if (am == null) {
            return;
        }
        am.cancel(pi);
        if (data != null && Api.array(data, "sessions").length() > 0) {
            am.set(AlarmManager.ELAPSED_REALTIME, SystemClock.elapsedRealtime() + 3 * 60_000L, pi);
        }
    }
}
