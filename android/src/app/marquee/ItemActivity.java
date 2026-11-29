package app.marquee;

import android.app.Activity;
import android.app.ActivityOptions;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * An item's page: its backdrop edge to edge, the title in Instrument Serif,
 * plays and watch time, who watched it, what they watched last, and more
 * like it. The poster you tapped flies into place.
 */
public class ItemActivity extends Activity {
    static final String EXTRA_ID = "id", EXTRA_SERIES = "series", EXTRA_POSTER = "poster";

    private String id, seriesName, posterUrl;
    private LinearLayout col;
    private Art art;
    private Poster poster;
    private View eyebrowRow;
    private TextView eyebrow, title, meta, overview;
    private TextView sPlays, sTime, sUsers, sLast;
    private LinearLayout actions, sections;
    private ScrollView scroll;
    private int bottomInset = 0;

    static void open(Activity a, String id, String seriesName, String posterUrl) {
        open(a, id, seriesName, posterUrl, null);
    }

    static void open(Activity a, String id, String seriesName, String posterUrl, View shared) {
        if (id == null || id.isEmpty()) {
            return;
        }
        Intent i = new Intent(a, ItemActivity.class).putExtra(EXTRA_ID, id).putExtra(EXTRA_SERIES, seriesName)
                .putExtra(EXTRA_POSTER, posterUrl);
        if (shared != null && K.motion() && posterUrl != null && Images.cached(posterUrl, Images.POSTER) != null) {
            shared.setTransitionName("poster");
            a.startActivity(i, ActivityOptions.makeSceneTransitionAnimation(a, shared, "poster").toBundle());
            shared.postDelayed(() -> shared.setTransitionName(null), 600);
        } else {
            a.startActivity(i);
        }
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        K.init(this);
        Ui.edgeToEdgeWindow(this);
        id = getIntent().getStringExtra(EXTRA_ID);
        seriesName = getIntent().getStringExtra(EXTRA_SERIES);
        posterUrl = getIntent().getStringExtra(EXTRA_POSTER);
        if (id == null) {
            finish();
            return;
        }
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(K.GROUND);
        scroll = new ScrollView(this);
        scroll.setDefaultFocusHighlightEnabled(false);
        scroll.setVerticalScrollBarEnabled(false);
        scroll.setClipToPadding(false);
        col = K.col(this);
        scroll.addView(col);
        root.addView(scroll, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));
        build();
        // the back and Jellyfin buttons float over the art; once the art scrolls away,
        // a graphite bar with the title fades in behind them
        final LinearLayout bar = K.row(this);
        bar.setPadding(K.dp(12), 0, K.dp(12), K.dp(8));
        final android.graphics.drawable.ColorDrawable barBg = new android.graphics.drawable.ColorDrawable(K.GROUND);
        barBg.setAlpha(0);
        bar.setBackground(barBg);
        final ImageView back = glass(R.drawable.i_back, "Back", v -> finishAfterTransition());
        bar.addView(back);
        barTitle = K.text(this, "", 17, K.INK, K.SEMIBOLD);
        K.one(barTitle);
        barTitle.setAlpha(0f);
        bar.addView(barTitle, K.margins(K.lp(0, K.WRAP, 1f), 8, 0, 8, 0));
        final ImageView ext = glass(R.drawable.i_external, "Open in Jellyfin", v -> openJellyfin());
        bar.addView(ext);
        FrameLayout.LayoutParams bp = new FrameLayout.LayoutParams(K.MATCH, K.WRAP, Gravity.TOP);
        root.addView(bar, bp);
        final View line = new View(this);
        line.setBackgroundColor(K.LINE);
        line.setAlpha(0f);
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(K.MATCH, Math.max(1, K.dp(1)), Gravity.TOP);
        root.addView(line, lp);
        setContentView(root);
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            int top, bottom;
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                top = i.top;
                bottom = i.bottom;
            } else {
                top = insets.getSystemWindowInsetTop();
                bottom = insets.getSystemWindowInsetBottom();
            }
            bar.setPadding(K.dp(12), top + K.dp(10), K.dp(12), K.dp(8));
            bottomInset = bottom;
            col.setPadding(0, 0, 0, bottom + K.dp(32));
            bar.post(() -> {
                lp.topMargin = bar.getHeight();
                line.setLayoutParams(lp);
            });
            return insets;
        });
        scroll.setOnScrollChangeListener((v, x, y, ox, oy) -> {
            float from = K.dp(400) - bar.getHeight() - K.dp(120), to = K.dp(400) - bar.getHeight();
            float f = Math.max(0f, Math.min(1f, (y - from) / Math.max(1f, to - from)));
            barBg.setAlpha(Math.round(f * 255));
            barTitle.setAlpha(f);
            line.setAlpha(f);
            back.getBackground().setAlpha(Math.round(128 * (1 - f)));
            ext.getBackground().setAlpha(Math.round(128 * (1 - f)));
        });
        load();
    }

    private TextView barTitle;

    private ImageView glass(int icon, String label, View.OnClickListener l) {
        ImageView b = K.iconButton(this, icon, label, l);
        b.setBackground(K.fill(0xFF0B0C0F, 22));
        b.getBackground().setAlpha(128);
        return b;
    }

    private void build() {
        FrameLayout top = new FrameLayout(this);
        art = Art.page(this);
        top.addView(art, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));
        LinearLayout t = K.col(this);
        eyebrowRow = K.row(this);
        View dot = K.dot(this, K.OK, 7, true);
        ((LinearLayout) eyebrowRow).addView(dot, K.margins(K.lp(K.dp(7), K.dp(7)), 0, 0, 8, 0));
        eyebrow = K.eyebrow(this, "", K.INK);
        ((LinearLayout) eyebrowRow).addView(eyebrow);
        eyebrowRow.setVisibility(View.GONE);
        t.addView(eyebrowRow, K.margins(K.lp(K.MATCH, K.WRAP), 0, 0, 0, 8));
        title = K.text(this, seriesName == null ? "" : seriesName, 56, K.INK, K.SERIF);
        title.setLetterSpacing(-0.01f);
        title.setAccessibilityHeading(true);
        t.addView(title);
        meta = K.text(this, "", 14, K.ON_ART, K.REGULAR);
        K.lineHeight(meta, 20);
        t.addView(meta, K.margins(K.lp(K.MATCH, K.WRAP), 0, 8, 0, 0));
        FrameLayout.LayoutParams tp = new FrameLayout.LayoutParams(K.MATCH, K.WRAP, Gravity.BOTTOM);
        tp.setMargins(K.dp(20), 0, K.dp(20), K.dp(6));
        top.addView(t, tp);
        col.addView(top, K.lp(K.MATCH, K.dp(400)));

        // poster and the numbers
        LinearLayout ps = K.row(this);
        ps.setGravity(Gravity.TOP);
        poster = new Poster(this, 96, 144, 8);
        poster.setTransitionName("poster");
        Bitmap cached = posterUrl == null ? null : Images.cached(posterUrl, Images.POSTER);
        if (cached != null) {
            poster.setImageBitmap(cached);
            poster.setTag(R.id.img_url, posterUrl);
        } else if (posterUrl != null) {
            poster.load(posterUrl);
        }
        ps.addView(poster);
        LinearLayout grid = K.col(this);
        LinearLayout g1 = K.row(this), g2 = K.row(this);
        sPlays = stat(g1, "Plays", false);
        sTime = stat(g1, "Watched", true);
        sUsers = stat(g2, "Viewers", false);
        sLast = stat(g2, "Last played", true);
        grid.addView(g1);
        grid.addView(K.hairline(this));
        grid.addView(g2);
        ps.addView(grid, K.margins(K.lp(0, K.WRAP, 1f), 18, 0, 0, 0));
        col.addView(ps, Screen.gutter(22));

        actions = K.row(this);
        col.addView(actions, Screen.gutter(22));
        overview = K.text(this, "", 15, K.MUTED, K.REGULAR);
        K.lineHeight(overview, 23);
        overview.setMaxLines(6);
        overview.setEllipsize(android.text.TextUtils.TruncateAt.END);
        overview.setOnClickListener(v -> overview.setMaxLines(overview.getMaxLines() == 6 ? 100 : 6));
        col.addView(overview, Screen.gutter(20));
        sections = K.col(this);
        col.addView(sections);
    }

    private TextView stat(LinearLayout row, String label, boolean right) {
        LinearLayout c = K.col(this);
        c.setPadding(right ? K.dp(14) : 0, K.dp(10), 0, K.dp(10));
        c.addView(K.text(this, label, 12, K.SUBTLE, K.REGULAR));
        TextView v = K.mono(this, "—", 24, K.INK);
        c.addView(v, K.margins(K.lp(K.MATCH, K.WRAP), 0, 4, 0, 0));
        if (right) {
            View line = new View(this);
            line.setBackgroundColor(K.LINE);
            row.addView(line, K.lp(Math.max(1, K.dp(1)), K.MATCH));
        }
        row.addView(c, K.lp(0, K.WRAP, 1f));
        return v;
    }

    private JSONObject detail;

    private void load() {
        new Thread(() -> {
            JSONObject d = null;
            JSONArray rows = null;
            try {
                d = Api.get(this, "/api/detail/item?id=" + Uri.encode(id));
                JSONObject m = d.optJSONObject("meta");
                String type = m == null ? "" : m.optString("Type");
                String name = Fmt.first(seriesName, m == null ? "" : m.optString("Name"));
                if ("Series".equals(type) && !name.isEmpty()) {
                    // plays are recorded per episode: gather the show's from its history
                    JSONObject a = Api.get(this, "/api/activity?page=1&limit=100&type=Episode&q=" + Uri.encode(name));
                    rows = new JSONArray();
                    JSONArray all = Api.array(a, "rows");
                    for (int i = 0; i < all.length(); i++) {
                        JSONObject r = all.optJSONObject(i);
                        if (r != null && name.equals(Rows.title(r))) {
                            rows.put(r);
                        }
                    }
                }
            } catch (Api.ApiException e) {
                final String msg = e.code == 401 ? "Sign in to Marquee to see this." : e.getMessage();
                runOnUiThread(() -> Notice.show(this, msg, K.CRIT));
            } catch (Exception e) {
                runOnUiThread(() -> Notice.show(this, "Can't reach Marquee right now.", K.WARN));
            }
            final JSONObject dd = d;
            final JSONArray rr = rows;
            runOnUiThread(() -> {
                if (dd != null && !isFinishing()) {
                    bind(dd, rr);
                }
            });
        }, "marquee-item").start();
    }

    private void bind(JSONObject d, JSONArray seriesRows) {
        detail = d;
        JSONObject m = d.optJSONObject("meta") == null ? new JSONObject() : d.optJSONObject("meta");
        JSONObject img = d.optJSONObject("images") == null ? new JSONObject() : d.optJSONObject("images");
        JSONObject st = d.optJSONObject("stats") == null ? new JSONObject() : d.optJSONObject("stats");
        String type = m.optString("Type");
        String name = Fmt.first(m.optString("Name"), st.optString("item_name"), seriesName);
        if ("Episode".equals(type) && !m.optString("SeriesName").isEmpty()) {
            name = m.optString("SeriesName");
        }
        title.setText(name);
        barTitle.setText(name);
        title.setTextSize(name.length() <= 14 ? 56 : name.length() <= 24 ? 44 : 36);
        K.lineHeight(title, name.length() <= 14 ? 54 : name.length() <= 24 ? 44 : 38);
        art.load(Fmt.first(img.optString("backdrop"), img.optString("poster")));
        if (poster.getDrawable() == null) {
            posterUrl = img.optString("poster");
            poster.load(posterUrl);
        }

        // "Series · 2024 · 2 seasons · Drama, Mystery"
        List<String> bits = new ArrayList<>();
        if ("Episode".equals(type)) {
            bits.add("S" + m.optInt("ParentIndexNumber") + " · E" + m.optInt("IndexNumber") + " · " + m.optString("Name"));
        } else {
            bits.add(Fmt.kind(type));
            if (m.optInt("ProductionYear") > 0) {
                bits.add(String.valueOf(m.optInt("ProductionYear")));
            }
            if ("Series".equals(type) && m.optInt("ChildCount") > 0) {
                bits.add(Fmt.plural(m.optInt("ChildCount"), "season", "seasons"));
            }
            long ticks = m.optLong("RunTimeTicks");
            if ("Movie".equals(type) && ticks > 0) {
                bits.add(Fmt.span(ticks / 10_000_000L));
            }
        }
        JSONArray genres = m.optJSONArray("Genres");
        if (genres != null && genres.length() > 0) {
            StringBuilder g = new StringBuilder();
            for (int i = 0; i < genres.length() && i < 2; i++) {
                g.append(i > 0 ? ", " : "").append(genres.optString(i));
            }
            bits.add(g.toString());
        }
        meta.setText(android.text.TextUtils.join(" · ", bits));

        Hub.Session w = Hub.get(this).watching(id, name);
        if (w != null) {
            eyebrow.setText((w.s("user") + " is watching").toUpperCase(java.util.Locale.getDefault()));
            eyebrowRow.setVisibility(View.VISIBLE);
        }

        // the numbers: a show's come from its episodes' history
        List<String[]> people = new ArrayList<>();
        if (seriesRows != null) {
            long secs = 0;
            Map<String, long[]> by = new LinkedHashMap<>();
            Map<String, String> last = new LinkedHashMap<>();
            for (int i = 0; i < seriesRows.length(); i++) {
                JSONObject r = seriesRows.optJSONObject(i);
                secs += r.optLong("played_seconds");
                String u = r.optString("user_name");
                long[] v = by.get(u);
                if (v == null) {
                    v = new long[2];
                    by.put(u, v);
                    last.put(u, Fmt.str(r, "started_at"));
                }
                v[0]++;
                v[1] += r.optLong("played_seconds");
            }
            sPlays.setText(Fmt.num(seriesRows.length()));
            sTime.setText(HomeScreen.num(String.valueOf(Math.round(secs / 3600.0)), " h"));
            sUsers.setText(Fmt.num(by.size()));
            sLast.setText(w != null ? "now" : seriesRows.length() > 0 ? shortAgo(Fmt.str(seriesRows.optJSONObject(0), "started_at")) : "—");
            for (Map.Entry<String, long[]> e : by.entrySet()) {
                people.add(new String[]{e.getKey(), e.getValue()[0] + " · " + Fmt.hours(e.getValue()[1]),
                        w != null && e.getKey().equals(w.s("user")) ? "now" : shortAgo(last.get(e.getKey()))});
            }
        } else {
            sPlays.setText(Fmt.num(st.optLong("plays")));
            sTime.setText(HomeScreen.num(String.valueOf(Math.round(st.optLong("secs") / 3600.0)), " h"));
            sUsers.setText(Fmt.num(st.optLong("users")));
            sLast.setText(w != null ? "now" : st.optString("last_seen").isEmpty() || st.isNull("last_seen") ? "—" : shortAgo(st.optString("last_seen")));
            JSONArray ws = Api.array(d, "watchers");
            for (int i = 0; i < ws.length(); i++) {
                JSONObject x = ws.optJSONObject(i);
                people.add(new String[]{x.optString("user_name"), x.optLong("plays") + " · " + Fmt.hours(x.optLong("secs")),
                        w != null && x.optString("user_name").equals(w.s("user")) ? "now" : shortAgo(Fmt.str(x, "last_seen"))});
            }
        }

        // actions
        actions.removeAllViews();
        TextView open = K.button(this, "Open in Jellyfin", K.PRIMARY, R.drawable.i_play);
        open.setOnClickListener(v -> openJellyfin());
        actions.addView(open, K.lp(0, K.dp(48), 1f));
        JSONArray trailers = m.optJSONArray("RemoteTrailers");
        final String trailer = trailers != null && trailers.length() > 0 ? trailers.optJSONObject(0).optString("Url") : "";
        if (!trailer.isEmpty()) {
            TextView tb = K.button(this, "Trailer", K.SECONDARY, 0);
            tb.setOnClickListener(v -> WebActivity.outside(this, trailer));
            actions.addView(tb, K.margins(K.lp(K.WRAP, K.dp(48)), 8, 0, 0, 0));
        }
        JSONObject prov = m.optJSONObject("ProviderIds");
        final String imdb = prov == null ? "" : prov.optString("Imdb");
        if (!imdb.isEmpty()) {
            TextView ib = K.button(this, "IMDb", K.SECONDARY, 0);
            ib.setOnClickListener(v -> WebActivity.outside(this, "https://www.imdb.com/title/" + imdb + "/"));
            actions.addView(ib, K.margins(K.lp(K.WRAP, K.dp(48)), 8, 0, 0, 0));
        }
        String ov = m.optString("Overview");
        overview.setText(ov);
        overview.setVisibility(ov.isEmpty() ? View.GONE : View.VISIBLE);

        sections.removeAllViews();
        int n = 1;
        if (!people.isEmpty()) {
            LinearLayout s = K.col(this);
            s.addView(K.section(this, String.format("%02d", n++), "Who watched", null, null));
            for (int i = 0; i < people.size() && i < 8; i++) {
                String[] p = people.get(i);
                LinearLayout r = K.row(this);
                r.setMinimumHeight(K.dp(52));
                TextView av = K.text(this, p[0].isEmpty() ? "?" : p[0].substring(0, 1).toUpperCase(), 12, K.INK, K.SEMIBOLD);
                av.setGravity(Gravity.CENTER);
                av.setBackground(K.fill(K.ACTIVE, 14));
                r.addView(av, K.lp(K.dp(28), K.dp(28)));
                r.addView(K.text(this, p[0], 15, K.INK, K.REGULAR), K.margins(K.lp(0, K.WRAP, 1f), 12, 0, 8, 0));
                r.addView(K.mono(this, p[1], 12, K.MUTED), K.lp(K.dp(96), K.WRAP));
                TextView l = K.mono(this, p[2], 12, "now".equals(p[2]) ? K.SIGNAL : K.SUBTLE);
                l.setGravity(Gravity.END);
                r.addView(l, K.lp(K.dp(60), K.WRAP));
                r.setContentDescription(p[0] + ": " + p[1] + ", last " + p[2]);
                r.setFocusable(true);
                s.addView(r);
                s.addView(K.hairline(this));
            }
            sections.addView(s, Screen.gutter(34));
        }
        if (seriesRows != null && seriesRows.length() > 0) {
            LinearLayout s = K.col(this);
            s.addView(K.section(this, String.format("%02d", n++), "Last played", null, null));
            for (int i = 0; i < seriesRows.length() && i < 4; i++) {
                JSONObject r = seriesRows.optJSONObject(i);
                LinearLayout row = K.row(this);
                row.setGravity(Gravity.TOP);
                row.setPadding(0, K.dp(12), 0, K.dp(12));
                String part = Rows.part(r);
                String se = part.contains(" · ") ? part.substring(0, part.lastIndexOf(" · ")) : part;
                String ep = part.contains(" · ") ? part.substring(part.lastIndexOf(" · ") + 3) : "";
                row.addView(K.mono(this, se, 12, K.SUBTLE), K.lp(K.dp(70), K.WRAP));
                LinearLayout tt = K.col(this);
                tt.addView(K.text(this, ep.isEmpty() ? Rows.title(r) : ep, 15, K.INK, K.REGULAR));
                String when = Rows.live(r) ? "watching now" : Fmt.ago(Fmt.str(r, "started_at")) + " · " + Fmt.span(r.optLong("played_seconds"));
                tt.addView(K.text(this, r.optString("user_name") + " · " + when, 13, Rows.live(r) ? K.SIGNAL : K.SUBTLE, K.REGULAR),
                        K.margins(K.lp(K.MATCH, K.WRAP), 0, 3, 0, 0));
                row.addView(tt, K.lp(0, K.WRAP, 1f));
                s.addView(row);
                s.addView(K.hairline(this));
            }
            sections.addView(s, Screen.gutter(34));
        }
        JSONArray rel = Api.array(d, "related");
        if (rel.length() > 0) {
            LinearLayout s = K.col(this);
            LinearLayout h = K.section(this, String.format("%02d", n), "More like this", null, null);
            h.setPadding(K.dp(20), 0, K.dp(20), 0);
            s.addView(h);
            HorizontalScrollView hs = new HorizontalScrollView(this);
            hs.setDefaultFocusHighlightEnabled(false);
            hs.setHorizontalScrollBarEnabled(false);
            hs.setClipToPadding(false);
            hs.setPadding(K.dp(20), K.dp(14), K.dp(8), 0);
            LinearLayout rail = K.row(this);
            rail.setGravity(Gravity.TOP);
            for (int i = 0; i < rel.length(); i++) {
                final JSONObject r = rel.optJSONObject(i);
                LinearLayout it = K.col(this);
                final Poster p = new Poster(this, 104, 156, 8);
                p.load(r.optString("poster"));
                it.addView(p);
                TextView tt = K.text(this, r.optString("name"), 13, K.INK, K.SEMIBOLD);
                K.one(tt);
                it.addView(tt, K.margins(K.lp(K.dp(104), K.WRAP), 0, 8, 0, 0));
                it.setContentDescription(r.optString("name"));
                it.setOnClickListener(v -> open(this, r.optString("id"), "Series".equals(r.optString("type")) ? r.optString("name") : null,
                        r.optString("poster"), p));
                K.pressScale(it);
                rail.addView(it, K.margins(K.lp(K.WRAP, K.WRAP), 0, 0, 12, 0));
            }
            hs.addView(rail);
            s.addView(hs);
            sections.addView(s, K.margins(K.lp(K.MATCH, K.WRAP), 0, 34, 0, 0));
        }
        if (K.motion()) {
            for (int i = 1; i < col.getChildCount(); i++) {
                K.rise(col.getChildAt(i), i);
            }
        }
    }

    private static String shortAgo(String iso) {
        String s = Fmt.ago(iso);
        return s.replace(" ago", "").replace(" min", " m").replace(" days", " d").replace("yesterday", "1 d");
    }

    /** Jellyfin's own page for this item: the live session's link, else built from the image host. */
    private void openJellyfin() {
        Hub.Session w = Hub.get(this).watching(id, null);
        if (w != null && !w.s("link").isEmpty()) {
            WebActivity.outside(this, w.s("link"));
            return;
        }
        String pic = "";
        if (detail != null && detail.optJSONObject("images") != null) {
            pic = detail.optJSONObject("images").optString("poster");
        }
        int at = pic.indexOf("/Items/");
        if (at > 0) {
            WebActivity.outside(this, pic.substring(0, at) + "/web/#/details?id=" + Uri.encode(id));
        } else {
            Notice.show(this, "Jellyfin's address isn't known yet.", K.WARN);
        }
    }
}
