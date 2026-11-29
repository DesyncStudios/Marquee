package app.marquee;

import android.text.SpannableStringBuilder;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.LocalDate;
import java.time.ZonedDateTime;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/** Live: throughput as pulse bars, then every stream in detail, then what ended today. */
final class LiveScreen extends Screen {
    private TextView sub, big, peak;
    private PulseBars bars;
    private TextView legend;
    private LinearLayout streams, ended;
    private View emptyState, endedSection;
    private final Map<String, Band> bands = new HashMap<>();
    private String endedShape = "";

    LiveScreen(MainActivity a) {
        super(a);
    }

    /** One stream: art, poster and title, the play-head, the spec sheet, actions. */
    private final class Band {
        final LinearLayout root;
        final Art art;
        final Poster poster;
        final View dot;
        final TextView eyebrow, title, subtitle, pos, rem;
        final Timeline line;
        final LinearLayout specs;
        final TextView ip;
        String shape = "";
        Hub.Session s;

        Band() {
            root = K.col(a);
            FrameLayout top = new FrameLayout(a);
            art = Art.band(a);
            top.addView(art, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));
            LinearLayout over = K.row(a);
            over.setGravity(Gravity.BOTTOM);
            poster = new Poster(a, 80, 120, 6);
            poster.setElevation(K.dp(10));
            over.addView(poster);
            LinearLayout t = K.col(a);
            LinearLayout eb = K.row(a);
            dot = K.dot(a, K.OK, 7, true);
            eb.addView(dot, K.margins(K.lp(K.dp(7), K.dp(7)), 0, 0, 8, 0));
            eyebrow = K.eyebrow(a, "PLAYING", K.INK);
            eb.addView(eyebrow);
            t.addView(eb);
            title = K.text(a, "", 34, K.INK, K.SERIF);
            K.lineHeight(title, 36);
            title.setMaxLines(2);
            title.setEllipsize(android.text.TextUtils.TruncateAt.END);
            t.addView(title, K.margins(K.lp(K.MATCH, K.WRAP), 0, 8, 0, 0));
            subtitle = K.text(a, "", 13, K.ON_ART, K.REGULAR);
            K.one(subtitle);
            t.addView(subtitle, K.margins(K.lp(K.MATCH, K.WRAP), 0, 4, 0, 0));
            over.addView(t, K.margins(K.lp(0, K.WRAP, 1f), 16, 0, 0, 0));
            FrameLayout.LayoutParams op = new FrameLayout.LayoutParams(K.MATCH, K.WRAP, Gravity.BOTTOM);
            op.setMargins(K.dp(20), 0, K.dp(20), 0);
            top.addView(over, op);
            root.addView(top, K.lp(K.MATCH, K.dp(230)));
            LinearLayout tr = K.row(a);
            tr.setPadding(K.dp(20), K.dp(16), K.dp(20), K.dp(6));
            pos = K.mono(a, "", 12, K.MUTED);
            tr.addView(pos, K.lp(0, K.WRAP, 1f));
            rem = K.mono(a, "", 12, K.SUBTLE);
            tr.addView(rem);
            root.addView(tr);
            line = new Timeline(a, 2, true);
            root.addView(line, K.lp(K.MATCH, K.dp(14)));
            specs = K.col(a);
            LinearLayout.LayoutParams sp = K.lp(K.MATCH, K.WRAP);
            sp.setMargins(K.dp(20), 0, K.dp(20), 0);
            root.addView(specs, sp);
            LinearLayout act = K.row(a);
            act.setPadding(K.dp(8), K.dp(4), K.dp(12), 0);
            TextView msg = K.button(a, "Send message", K.QUIET, R.drawable.i_message);
            msg.setOnClickListener(v -> WebActivity.open(a, "/broadcast", "Broadcast"));
            act.addView(msg, K.lp(K.WRAP, K.dp(44)));
            TextView open = K.button(a, "Open title", K.QUIET, 0);
            android.graphics.drawable.Drawable ch = a.getDrawable(R.drawable.i_chevron).mutate();
            ch.setTint(K.INK);
            ch.setBounds(0, 0, K.dp(16), K.dp(16));
            open.setCompoundDrawables(null, null, ch, null);
            open.setCompoundDrawablePadding(K.dp(4));
            open.setOnClickListener(v -> openTitle());
            act.addView(open, K.lp(K.WRAP, K.dp(44)));
            act.addView(K.grow(a));
            ip = K.mono(a, "", 11, K.SUBTLE);
            act.addView(ip);
            root.addView(act);
            top.setOnClickListener(v -> openTitle());
        }

        void openTitle() {
            if (s == null) {
                return;
            }
            boolean ep = "Episode".equals(s.s("type"));
            String series = ep ? s.s("series") : null;
            // the show's page for episodes, when we know the show; else the item itself
            ItemActivity.open(a, s.s("id"), series, s.s("poster"), poster);
        }

        void bind(Hub.Session x) {
            s = x;
            String shp = x.s("id") + x.paused + x.s("video") + x.s("bitrate") + x.s("play_method");
            if (!shp.equals(shape)) {
                boolean newItem = !shape.startsWith(x.s("id"));
                shape = shp;
                if (newItem) {
                    art.load(Fmt.first(x.s("backdrop"), x.s("poster")));
                    poster.load(x.s("poster"));
                }
                title.setText(Fmt.first(x.s("show"), x.s("title")));
                String se = x.s("se");
                String st = "Episode".equals(x.s("type")) && !se.isEmpty()
                        ? se.replaceAll("S0?(\\d+)E0?(\\d+)", "S$1 · E$2") + " · " + x.s("title") : x.s("subtitle");
                subtitle.setText(st);
                if (x.paused) {
                    K.stopBlink(dot);
                    K.tintDot(dot, K.SUBTLE);
                    eyebrow.setText("PAUSED");
                    eyebrow.setTextColor(K.MUTED);
                } else {
                    K.tintDot(dot, K.OK);
                    K.blink(dot);
                    eyebrow.setText("PLAYING");
                    eyebrow.setTextColor(K.INK);
                }
                specs.removeAllViews();
                boolean tc = x.j.optBoolean("is_transcode");
                String method = tc ? "Transcoding" : ("Direct Stream".equals(x.s("play_method")) ? "Direct stream" : "Direct play");
                addPair(K.spec(a, "Viewer", x.s("user"), false, K.INK), K.spec(a, "Device", Fmt.first(x.s("player"), x.s("client")), false, K.INK));
                LinearLayout pb = K.col(a);
                pb.addView(K.text(a, "Playback", 12, K.SUBTLE, K.REGULAR));
                TextView pv = K.text(a, method, 14, tc ? K.WARN : K.OK, K.REGULAR);
                android.graphics.drawable.Drawable ic = a.getDrawable(tc ? R.drawable.i_refresh : R.drawable.i_check).mutate();
                ic.setTint(tc ? K.WARN : K.OK);
                ic.setBounds(0, 0, K.dp(14), K.dp(14));
                pv.setCompoundDrawables(ic, null, null, null);
                pv.setCompoundDrawablePadding(K.dp(6));
                pb.addView(pv, K.margins(K.lp(K.MATCH, K.WRAP), 0, 4, 0, 0));
                addPair(pb, K.spec(a, "Bitrate", Fmt.first(x.s("bitrate").replace("Mbps", "Mb/s"), "—"), true, K.INK));
                String video = x.s("video") + (x.s("container").isEmpty() ? "" : " · " + x.s("container"));
                addPair(K.spec(a, "Video", Fmt.first(video.trim(), "—"), true, K.INK), K.spec(a, "Audio", Fmt.first(x.s("audio"), "—"), true, K.INK));
                String addr = x.s("device_ip");
                ip.setText(addr.startsWith("192.168.") || addr.startsWith("10.") || addr.startsWith("172.") ? addr : addr.isEmpty() ? "" : "remote");
                root.setContentDescription(null);
            }
            tick();
        }

        private void addPair(View l, View r) {
            LinearLayout row = K.row(a);
            row.setGravity(Gravity.TOP);
            l.setPadding(0, K.dp(12), K.dp(12), K.dp(12));
            r.setPadding(0, K.dp(12), 0, K.dp(12));
            row.addView(l, K.lp(0, K.WRAP, 1f));
            row.addView(r, K.lp(0, K.WRAP, 1f));
            specs.addView(row);
            specs.addView(K.hairline(a));
        }

        void tick() {
            if (s == null) {
                return;
            }
            line.set(s.progress(), s.paused);
            pos.setText(Fmt.clock(s.position()));
            double r = s.remaining();
            if (s.paused) {
                rem.setText("−" + Fmt.clock(r) + " · paused");
            } else if (s.runtime > 0) {
                rem.setText("−" + Fmt.clock(r) + " · ends " + Fmt.time(a, ZonedDateTime.now().plusSeconds((long) r)));
            }
        }
    }

    @Override
    View build() {
        RefreshScroll s = page();
        sub = K.mono(a, "", 12, K.SUBTLE);
        View dot = K.dot(a, K.OK, 6, true);
        col.addView(header("Live", statusLine(a, dot, sub)));

        LinearLayout tp = K.col(a);
        tp.addView(K.section(a, "01", "Throughput", "last 60 s", null));
        LinearLayout nums = K.row(a);
        nums.setGravity(Gravity.BOTTOM);
        big = K.mono(a, "0.0", 44, K.INK);
        big.setLetterSpacing(-0.04f);
        nums.addView(big, K.lp(0, K.WRAP, 1f));
        peak = K.mono(a, "", 12, K.SUBTLE);
        peak.setGravity(Gravity.END);
        K.lineHeight(peak, 17);
        nums.addView(peak);
        tp.addView(nums, K.margins(K.lp(K.MATCH, K.WRAP), 0, 10, 0, 0));
        bars = new PulseBars(a, 50, 5, 2).fit();
        tp.addView(bars, K.margins(K.lp(K.MATCH, K.dp(72)), 0, 14, 0, 0));
        tp.addView(K.hairline(a), K.margins(K.lp(K.MATCH, Math.max(1, K.dp(1))), 0, 12, 0, 0));
        legend = K.mono(a, "", 12, K.MUTED);
        tp.addView(legend, K.margins(K.lp(K.MATCH, K.WRAP), 0, 12, 0, 0));
        col.addView(tp, gutter(26));

        LinearLayout sh = K.section(a, "02", "Streams", null, null);
        sh.setPadding(K.dp(20), 0, K.dp(20), 0);
        col.addView(sh, K.margins(K.lp(K.MATCH, K.WRAP), 0, 36, 0, 0));
        streams = K.col(a);
        col.addView(streams, K.margins(K.lp(K.MATCH, K.WRAP), 0, 8, 0, 0));
        emptyState = empty(a, R.drawable.i_live, "Nobody is watching",
                "Streams show up here the moment they start: what's playing, on which device, and how well it's streaming.");
        col.addView(emptyState);

        LinearLayout en = K.col(a);
        en.addView(K.section(a, "03", "Ended today", "All", v -> a.show(MainActivity.ACTIVITY)));
        ended = K.col(a);
        en.addView(ended);
        endedSection = en;
        col.addView(en, gutter(36));
        bind();
        return s;
    }

    @Override
    public void onHub(int what) {
        if ((what & (Hub.SESSIONS | Hub.ACTIVITY | Hub.STATE)) != 0) {
            bind();
        }
    }

    @Override
    public void onTick() {
        for (Band b : bands.values()) {
            b.tick();
        }
        bindNumbers(true);
    }

    private void bind() {
        sub.setText(hub.liveFeed() ? ("websocket".equals(hub.mode) ? "live feed on · updates as they happen" : "live feed on · checks every 10 s")
                : "connecting to the live feed…");
        Set<String> keep = new HashSet<>();
        int i = 0;
        for (Hub.Session s : hub.sessions) {
            keep.add(s.key);
            Band b = bands.get(s.key);
            if (b == null) {
                b = new Band();
                bands.put(s.key, b);
                LinearLayout.LayoutParams lp = K.lp(K.MATCH, K.WRAP);
                lp.topMargin = K.dp(i == 0 ? 8 : 28);
                streams.addView(b.root, Math.min(i, streams.getChildCount()), lp);
                if (K.motion()) {
                    b.root.setAlpha(0f);
                    b.root.setTranslationX(K.dp(24));
                    b.root.animate().alpha(1f).translationX(0).setDuration(320).start();
                }
            }
            b.bind(s);
            i++;
        }
        for (String k : new HashSet<>(bands.keySet())) {
            if (!keep.contains(k)) {
                final Band gone = bands.remove(k);
                if (K.motion()) {
                    gone.root.animate().alpha(0f).setDuration(260).withEndAction(() -> streams.removeView(gone.root)).start();
                } else {
                    streams.removeView(gone.root);
                }
            }
        }
        emptyState.setVisibility(hub.sessions.isEmpty() ? View.VISIBLE : View.GONE);
        bindNumbers(false);
        bindEnded();
    }

    private void bindNumbers(boolean tick) {
        double now = hub.mbpsNow();
        big.setText(HomeScreen.num(String.format(Locale.US, "%.1f", now), " Mb/s"));
        float mx = 0, sum = 0;
        int n = 0;
        for (int i = Hub.SAMPLES - Math.max(1, hub.samples()); i < Hub.SAMPLES; i++) {
            mx = Math.max(mx, hub.tp[i]);
            sum += hub.tp[i];
            n++;
        }
        peak.setText(String.format(Locale.US, "peak %.1f\navg %.1f", mx, n == 0 ? 0 : sum / n));
        bars.set(hub.tp.clone(), tick);
        int direct = 0, tc = 0;
        for (Hub.Session s : hub.sessions) {
            if (s.j.optBoolean("is_transcode")) {
                tc++;
            } else {
                direct++;
            }
        }
        SpannableStringBuilder b = new SpannableStringBuilder();
        K.add(b, Fmt.plural(hub.sessions.size(), "stream", "streams"), K.MUTED, null);
        if (direct > 0) {
            K.add(b, "   " + direct + " direct", K.OK, null);
        }
        if (tc > 0) {
            K.add(b, "   " + tc + " transcoding", K.WARN, null);
        }
        legend.setText(b);
    }

    private void bindEnded() {
        JSONArray rows = hub.activity;
        StringBuilder shape = new StringBuilder();
        LocalDate today = LocalDate.now();
        java.util.List<JSONObject> list = new java.util.ArrayList<>();
        for (int i = 0; i < rows.length() && list.size() < 5; i++) {
            JSONObject r = rows.optJSONObject(i);
            if (r == null || Rows.live(r)) {
                continue;
            }
            ZonedDateTime t = Fmt.local(Fmt.str(r, "started_at"));
            if (t != null && t.toLocalDate().equals(today)) {
                list.add(r);
                shape.append(r.optInt("id")).append(',');
            }
        }
        if (shape.toString().equals(endedShape)) {
            return;
        }
        endedShape = shape.toString();
        ended.removeAllViews();
        endedSection.setVisibility(list.isEmpty() ? View.GONE : View.VISIBLE);
        for (int i = 0; i < list.size(); i++) {
            ended.addView(Rows.ledger(a, list.get(i), false));
            if (i < list.size() - 1) {
                ended.addView(K.hairline(a));
            }
        }
    }
}
