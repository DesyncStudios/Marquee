package app.marquee;

import android.content.Context;
import android.text.format.DateFormat;

import org.json.JSONObject;

import java.text.NumberFormat;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.TextStyle;
import java.util.Locale;

/** Numbers, durations and times in Marquee's voice: "1 h 12 m", "2 min ago", "ends 21:48". */
final class Fmt {
    private Fmt() {
    }

    static final NumberFormat INT = NumberFormat.getIntegerInstance();

    static String num(long n) {
        return INT.format(n);
    }

    /** "1:23:45" / "52:10" -> seconds. */
    static double clock(String s) {
        if (s == null || s.isEmpty()) {
            return 0;
        }
        double total = 0;
        for (String part : s.trim().split(":")) {
            try {
                total = total * 60 + Double.parseDouble(part);
            } catch (NumberFormatException e) {
                return 0;
            }
        }
        return total;
    }

    /** seconds -> "1:23:45" / "52:10". */
    static String clock(double secs) {
        long s = Math.max(0, Math.round(secs));
        long h = s / 3600, m = (s % 3600) / 60, sec = s % 60;
        return h > 0 ? String.format(Locale.US, "%d:%02d:%02d", h, m, sec) : String.format(Locale.US, "%d:%02d", m, sec);
    }

    /** seconds -> "1 h 12 m", "52 m", "40 s". */
    static String span(long secs) {
        if (secs < 60) {
            return secs + " s";
        }
        long h = secs / 3600, m = (secs % 3600) / 60;
        return h > 0 ? (m > 0 ? h + " h " + m + " m" : h + " h") : m + " m";
    }

    /** seconds -> "212 h" (totals). */
    static String hours(long secs) {
        long h = Math.round(secs / 3600.0);
        return h >= 1 ? num(h) + " h" : Math.max(0, secs / 60) + " m";
    }

    static Instant instant(String iso) {
        if (iso == null || iso.isEmpty() || "null".equals(iso)) {
            return null;
        }
        String s = iso.trim().replace(' ', 'T');
        try {
            return OffsetDateTime.parse(s).toInstant();
        } catch (Exception ignored) {
            // naive local time (imported history)
        }
        try {
            if (s.endsWith("Z")) {
                return Instant.parse(s);
            }
            return LocalDateTime.parse(s).atZone(ZoneId.systemDefault()).toInstant();
        } catch (Exception e) {
            return null;
        }
    }

    static ZonedDateTime local(String iso) {
        Instant i = instant(iso);
        return i == null ? null : i.atZone(ZoneId.systemDefault());
    }

    /** The phone's clock style: "21:48" or "9:48 PM". */
    static String time(Context c, ZonedDateTime t) {
        if (t == null) {
            return "";
        }
        return t.format(DateTimeFormatter.ofPattern(DateFormat.is24HourFormat(c) ? "HH:mm" : "h:mm a", Locale.getDefault()));
    }

    static String time(Context c, String iso) {
        return time(c, local(iso));
    }

    /** "just now", "12 s ago", "4 min ago", "2 h ago", "yesterday", "3 days ago", "Nov 2". */
    static String ago(String iso) {
        Instant i = instant(iso);
        if (i == null) {
            return "";
        }
        long s = Math.max(0, Duration.between(i, Instant.now()).getSeconds());
        if (s < 10) {
            return "just now";
        }
        if (s < 60) {
            return s + " s ago";
        }
        if (s < 3600) {
            return (s / 60) + " min ago";
        }
        if (s < 86400) {
            return (s / 3600) + " h ago";
        }
        long days = Duration.between(i.atZone(ZoneId.systemDefault()).toLocalDate().atStartOfDay(),
                LocalDate.now().atStartOfDay()).toDays();
        if (days <= 1) {
            return "yesterday";
        }
        if (days < 7) {
            return days + " days ago";
        }
        return i.atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("MMM d", Locale.getDefault()));
    }

    /** Short "added" words for posters: "today", "yesterday", "3 days", "Nov 2". */
    static String added(String iso) {
        ZonedDateTime t = local(iso);
        if (t == null) {
            return "";
        }
        long days = Duration.between(t.toLocalDate().atStartOfDay(), LocalDate.now().atStartOfDay()).toDays();
        if (days <= 0) {
            return "today";
        }
        if (days == 1) {
            return "yesterday";
        }
        if (days < 7) {
            return days + " days";
        }
        return t.format(DateTimeFormatter.ofPattern("MMM d", Locale.getDefault()));
    }

    /** Day headings: "Today", "Yesterday", "Tuesday 25 November". */
    static String day(LocalDate d) {
        LocalDate today = LocalDate.now();
        if (d.equals(today)) {
            return "Today";
        }
        if (d.equals(today.minusDays(1))) {
            return "Yesterday";
        }
        String wd = d.getDayOfWeek().getDisplayName(TextStyle.FULL, Locale.getDefault());
        String mo = d.getMonth().getDisplayName(TextStyle.FULL, Locale.getDefault());
        return wd + " " + d.getDayOfMonth() + " " + mo + (d.getYear() != today.getYear() ? " " + d.getYear() : "");
    }

    /** Alert log stamps: "Nov 24 03:12". */
    static String stamp(Context c, String iso) {
        ZonedDateTime t = local(iso);
        if (t == null) {
            return "";
        }
        return t.format(DateTimeFormatter.ofPattern("MMM d", Locale.getDefault())) + " " + time(c, t);
    }

    static String bytes(double b) {
        String[] u = {"B", "KB", "MB", "GB", "TB", "PB"};
        int i = 0;
        while (b >= 1024 && i < u.length - 1) {
            b /= 1024;
            i++;
        }
        return (i < 2 ? String.format(Locale.US, "%.0f", b) : String.format(Locale.US, "%.1f", b)) + " " + u[i];
    }

    /** "Movie" -> "Film", "Series"/"Episode" -> "Series". */
    static String kind(String type) {
        if ("Movie".equals(type)) {
            return "Film";
        }
        if ("Series".equals(type) || "Episode".equals(type) || "Season".equals(type)) {
            return "Series";
        }
        if ("Audio".equals(type) || "MusicAlbum".equals(type)) {
            return "Music";
        }
        return type == null ? "" : type;
    }

    /** "DirectPlay" / "Direct Play" -> "direct play"; transcodes -> "transcode". */
    static String method(String m) {
        String s = m == null ? "" : m.toLowerCase(Locale.US);
        if (s.contains("transcode")) {
            return "transcode";
        }
        if (s.contains("stream")) {
            return "direct stream";
        }
        return s.isEmpty() ? "" : "direct play";
    }

    static String str(JSONObject o, String key) {
        if (o == null || o.isNull(key)) {
            return "";
        }
        return o.optString(key, "");
    }

    static String first(String... options) {
        for (String o : options) {
            if (o != null && !o.isEmpty() && !"null".equals(o)) {
                return o;
            }
        }
        return "";
    }

    static String plural(long n, String one, String many) {
        return num(n) + " " + (n == 1 ? one : many);
    }
}
