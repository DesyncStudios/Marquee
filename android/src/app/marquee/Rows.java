package app.marquee;

import android.app.Activity;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONObject;

import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Reading playback rows (activity, history) in plain words, and the ledger row they're shown in. */
final class Rows {
    private static final Pattern SE = Pattern.compile("S(\\d+)E(\\d+)");
    private static final Pattern YEAR = Pattern.compile(" \\((\\d{4})\\)$");

    private Rows() {
    }

    static boolean episode(JSONObject r) {
        return "Episode".equals(r.optString("item_type"));
    }

    /** "Harbor Lights" (the series for episodes; films without their year). */
    static String title(JSONObject r) {
        String d = Fmt.str(r, "display_title");
        if (episode(r) && d.contains(" · ")) {
            return d.substring(0, d.indexOf(" · "));
        }
        return YEAR.matcher(d).replaceFirst("");
    }

    /** "S2 · E4 · The Keeper" for episodes, else "". */
    static String part(JSONObject r) {
        String d = Fmt.str(r, "display_title");
        if (!episode(r) || !d.contains(" · ")) {
            return "";
        }
        String rest = d.substring(d.indexOf(" · ") + 3);
        Matcher m = SE.matcher(rest);
        if (m.find()) {
            String name = rest.substring(m.end()).replaceFirst("^ · ", "");
            String se = "S" + Integer.parseInt(m.group(1)) + " · E" + Integer.parseInt(m.group(2));
            return name.isEmpty() ? se : se + " · " + name;
        }
        return rest;
    }

    static String device(JSONObject r) {
        return Fmt.first(Fmt.str(r, "device"), Fmt.str(r, "client"));
    }

    static boolean live(JSONObject r) {
        return r.optInt("active", 0) == 1 || r.optBoolean("active", false);
    }

    /** "1 h 12 m · transcode" */
    static String meta(JSONObject r) {
        long secs = r.optLong("played_seconds", 0);
        String m = Fmt.method(Fmt.str(r, "play_method"));
        StringBuilder b = new StringBuilder();
        if (live(r)) {
            b.append("watching now");
            if (secs > 0) {
                b.append(" · ").append(Fmt.span(secs));
            }
        } else if (secs > 0) {
            b.append(Fmt.span(secs));
        }
        if (!m.isEmpty()) {
            b.append(b.length() > 0 ? " · " : "").append(m);
        }
        return b.toString();
    }

    /** The ledger row: time, title, who/what, meta, poster on the right. */
    static LinearLayout ledger(final Activity a, JSONObject r, boolean rail) {
        LinearLayout row = K.row(a);
        row.setGravity(Gravity.TOP);
        row.setPadding(0, K.dp(12), 0, K.dp(12));
        TextView time = K.mono(a, Fmt.time(a, Fmt.str(r, "started_at")), 12, K.SUBTLE);
        // "21:04" or "9:04 PM": the column fits the phone's clock style on one line
        boolean h24 = android.text.format.DateFormat.is24HourFormat(a);
        time.setMaxLines(1);
        row.addView(time, K.margins(K.lp(K.dp(h24 ? (rail ? 48 : 52) : 68), K.WRAP), 0, 2, 0, 0));
        if (rail) {
            View d = K.dot(a, live(r) ? K.SIGNAL : K.BAR_RECENT, 7, live(r));
            row.addView(d, K.margins(K.lp(K.dp(7), K.dp(7)), 0, 6, 10, 0));
        }
        LinearLayout text = K.col(a);
        boolean ep = episode(r);
        String who = Fmt.str(r, "user_name");
        TextView t = K.text(a, title(r), 15, K.INK, K.SEMIBOLD);
        K.one(t);
        text.addView(t);
        String part = part(r);
        String line2 = who + (ep && !part.isEmpty() ? " · " + part : "") + (device(r).isEmpty() ? "" : " · " + device(r));
        TextView w = K.text(a, line2, 13, K.MUTED, K.REGULAR);
        K.one(w);
        text.addView(w, K.margins(K.lp(K.MATCH, K.WRAP), 0, 4, 0, 0));
        TextView m = K.mono(a, meta(r), 11, live(r) ? K.SIGNAL : K.SUBTLE);
        K.one(m);
        text.addView(m, K.margins(K.lp(K.MATCH, K.WRAP), 0, 5, 0, 0));
        row.addView(text, K.lp(0, K.WRAP, 1f));
        Poster p = new Poster(a, 40, 60, 4);
        p.load(Fmt.str(r, "poster"));
        row.addView(p, K.margins(K.lp(K.dp(40), K.dp(60)), 12, 0, 0, 0));
        // episodes open their show's page (people think in shows), films their own
        final String id = ep && !Fmt.str(r, "series_id").isEmpty() ? Fmt.str(r, "series_id") : Fmt.str(r, "item_id");
        final String poster = Fmt.str(r, "poster");
        row.setContentDescription(who + " watched " + title(r) + (part.isEmpty() ? "" : ", " + part) + ". " + meta(r));
        if (!id.isEmpty()) {
            row.setOnClickListener(v -> ItemActivity.open(a, id, ep ? title(r) : null, poster));
            K.ripple(row);
        }
        return row;
    }

    static String lower(String s) {
        return s == null ? "" : s.toLowerCase(Locale.getDefault());
    }
}
