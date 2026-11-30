package app.marquee;

import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.AbsoluteSizeSpan;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/**
 * Home: the verdict, what's playing (edge-to-edge art and a full-width
 * play-head), the server's pulse, the newest posters, what's watched most,
 * and the latest activity.
 */
final class HomeScreen extends Screen {
    private LogoView logo;
    private TextView server, verdict, statusText;
    private View statusDot;
    private LinearLayout updateBar;
    private FrameLayout hero;
    private Art heroArt;
    private View heroDot;
    private TextView heroEyebrow, heroCount, heroTitle, heroSub, heroMeta;
    private LinearLayout timeBox;
    private TextView posText, remText;
    private Timeline timeline;
    private LinearLayout others;
    private TextView tpValue, stValue, plValue, drLabel, drValue;
    private PulseBars tpBars, stBars, plBars, drBars;
    private TextView drWord;
    private LinearLayout recentRail, topList, feedList;
    private View recentSection, topSection, feedSection;
    private String focusKey = "";
    private String heroShape = "";
    private boolean risen = false, counted = false;

    HomeScreen(MainActivity a) {
        super(a);
    }

    @Override
    View build() {
        RefreshScroll s = page();
        // header: the logo (its bars move while something plays) and the server's name
        LinearLayout h = K.row(a);
        h.setPadding(K.dp(20), K.dp(14), K.dp(12), 0);
        logo = new LogoView(a, 14);
        h.addView(logo, K.lp(K.dp(28), K.dp(28)));
        server = K.text(a, hub.serverName(), 16, K.INK, K.SEMIBOLD);
        server.setLetterSpacing(-0.035f);
        K.one(server);
        h.addView(server, K.margins(K.lp(0, K.WRAP, 1f), 10, 0, 0, 0));
        h.addView(K.iconButton(a, R.drawable.i_more, "More", v -> a.openMore()));
        col.addView(h);

        LinearLayout vbox = K.col(a);
        verdict = K.text(a, "", 27, K.DIM, K.MEDIUM);
        verdict.setLetterSpacing(-0.03f);
        K.lineHeight(verdict, 33);
        vbox.addView(verdict);
        statusDot = K.dot(a, K.OK, 6, true);
        statusText = K.mono(a, "", 12, K.SUBTLE);
        K.one(statusText);
        vbox.addView(statusLine(a, statusDot, statusText), K.margins(K.lp(K.MATCH, K.WRAP), 0, 16, 0, 0));
        col.addView(vbox, gutter(22));

        updateBar = K.row(a);
        updateBar.setVisibility(View.GONE);
        col.addView(updateBar, gutter(16));

        // what's playing, edge to edge
        hero = new FrameLayout(a);
        heroArt = Art.hero(a);
        hero.addView(heroArt, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));
        LinearLayout ht = K.col(a);
        LinearLayout eb = K.row(a);
        heroDot = K.dot(a, K.OK, 7, true);
        eb.addView(heroDot, K.margins(K.lp(K.dp(7), K.dp(7)), 0, 0, 8, 0));
        heroEyebrow = K.eyebrow(a, "NOW PLAYING", K.INK);
        eb.addView(heroEyebrow, K.lp(0, K.WRAP, 1f));
        heroCount = K.mono(a, "", 12, K.MUTED);
        eb.addView(heroCount);
        ht.addView(eb);
        heroTitle = K.text(a, "", 50, K.INK, K.SERIF);
        heroTitle.setLetterSpacing(-0.01f);
        K.lineHeight(heroTitle, 50);
        heroTitle.setMaxLines(2);
        heroTitle.setEllipsize(android.text.TextUtils.TruncateAt.END);
        ht.addView(heroTitle, K.margins(K.lp(K.MATCH, K.WRAP), 0, 10, 0, 0));
        heroSub = K.text(a, "", 14, K.ON_ART, K.REGULAR);
        K.one(heroSub);
        ht.addView(heroSub, K.margins(K.lp(K.MATCH, K.WRAP), 0, 8, 0, 0));
        heroMeta = K.text(a, "", 13, K.SUBTLE, K.REGULAR);
        K.one(heroMeta);
        ht.addView(heroMeta, K.margins(K.lp(K.MATCH, K.WRAP), 0, 3, 0, 0));
        FrameLayout.LayoutParams htp = new FrameLayout.LayoutParams(K.MATCH, K.WRAP, Gravity.BOTTOM);
        htp.setMargins(K.dp(20), 0, K.dp(20), K.dp(6));
        hero.addView(ht, htp);
        hero.setOnClickListener(v -> openFocus());
        col.addView(hero, K.margins(K.lp(K.MATCH, K.dp(330)), 0, 22, 0, 0));

        timeBox = K.col(a);
        LinearLayout tr = K.row(a);
        tr.setPadding(K.dp(20), K.dp(14), K.dp(20), K.dp(6));
        posText = K.mono(a, "", 12, K.MUTED);
        tr.addView(posText, K.lp(0, K.WRAP, 1f));
        remText = K.mono(a, "", 12, K.SUBTLE);
        tr.addView(remText);
        timeBox.addView(tr);
        timeline = new Timeline(a, 2, true);
        timeBox.addView(timeline, K.lp(K.MATCH, K.dp(14)));
        col.addView(timeBox);

        others = K.col(a);
        col.addView(others, gutter(4));

        // 01 the server's pulse: four instruments, no boxes
        LinearLayout pulse = K.col(a);
        pulse.addView(K.section(a, "01", "Server pulse", "Server", v -> a.show(MainActivity.SERVER)));
        LinearLayout r1 = K.row(a), r2 = K.row(a);
        r1.setGravity(Gravity.FILL_VERTICAL);
        r2.setGravity(Gravity.FILL_VERTICAL);
        tpValue = bigNumber();
        tpBars = new PulseBars(a, 28, 3, 2).fit();
        r1.addView(cell("Throughput", tpValue, tpBars, v -> a.show(MainActivity.LIVE), false), K.lp(0, K.WRAP, 1f));
        r1.addView(vline());
        stValue = bigNumber();
        stBars = new PulseBars(a, 28, 3, 2).fit();
        r1.addView(cell("Streaming", stValue, stBars, v -> a.show(MainActivity.LIVE), true), K.lp(0, K.WRAP, 1f));
        plValue = bigNumber();
        plBars = new PulseBars(a, 28, 3, 2).fit();
        plBars.colors(K.SIGNAL, K.BAR_RECENT, K.BAR);
        r2.addView(cell("Plays · 30 days", plValue, plBars, v -> a.show(MainActivity.ACTIVITY), false), K.lp(0, K.WRAP, 1f));
        r2.addView(vline());
        drValue = bigNumber();
        drBars = new PulseBars(a, 8, 16, 5).left();
        LinearLayout drViz = K.row(a);
        drViz.addView(drBars, K.lp(K.dp(110), K.dp(24)));
        drWord = K.mono(a, "", 11, K.OK);
        drViz.addView(drWord, K.margins(K.lp(K.WRAP, K.WRAP), 6, 0, 0, 0));
        LinearLayout drCell = cell("Drives", drValue, drViz, v -> a.show(MainActivity.SERVER), true);
        drLabel = (TextView) drCell.getChildAt(0);
        r2.addView(drCell, K.lp(0, K.WRAP, 1f));
        pulse.addView(r1, K.margins(K.lp(K.MATCH, K.WRAP), 0, 4, 0, 0));
        pulse.addView(K.hairline(a));
        pulse.addView(r2);
        col.addView(pulse, gutter(36));

        // 02 recently added
        LinearLayout rec = K.col(a);
        LinearLayout rh = K.section(a, "02", "Recently added", "Library", v -> LibraryActivity.open(a));
        rh.setPadding(K.dp(20), 0, K.dp(20), 0);
        rec.addView(rh);
        HorizontalScrollView hs = new HorizontalScrollView(a);
        hs.setDefaultFocusHighlightEnabled(false);
        hs.setHorizontalScrollBarEnabled(false);
        hs.setClipToPadding(false);
        hs.setPadding(K.dp(20), K.dp(12), K.dp(8), 0);
        recentRail = K.row(a);
        recentRail.setGravity(Gravity.TOP);
        hs.addView(recentRail);
        rec.addView(hs);
        recentSection = rec;
        col.addView(rec, K.margins(K.lp(K.MATCH, K.WRAP), 0, 36, 0, 0));

        // 03 most watched
        LinearLayout top = K.col(a);
        top.addView(K.section(a, "03", "Most watched", "30 days", null));
        topList = K.col(a);
        top.addView(topList);
        topSection = top;
        col.addView(top, gutter(36));

        // 04 activity
        LinearLayout feed = K.col(a);
        feed.addView(K.section(a, "04", "Activity", "All", v -> a.show(MainActivity.ACTIVITY)));
        feedList = K.col(a);
        feed.addView(feedList);
        feedSection = feed;
        col.addView(feed, gutter(36));

        bindAll();
        return s;
    }

    private TextView bigNumber() {
        TextView t = K.mono(a, "—", 32, K.INK);
        t.setLetterSpacing(-0.03f);
        K.one(t);
        return t;
    }

    private View vline() {
        View v = new View(a);
        v.setBackgroundColor(K.LINE);
        v.setLayoutParams(K.lp(Math.max(1, K.dp(1)), K.MATCH));
        return v;
    }

    private LinearLayout cell(String label, TextView value, View viz, View.OnClickListener l, boolean right) {
        LinearLayout c = K.col(a);
        c.setPadding(right ? K.dp(16) : 0, K.dp(16), right ? 0 : K.dp(16), K.dp(16));
        c.addView(K.text(a, label, 12, K.SUBTLE, K.REGULAR));
        c.addView(value, K.margins(K.lp(K.MATCH, K.WRAP), 0, 6, 0, 0));
        c.addView(viz, K.margins(K.lp(K.MATCH, K.dp(24)), 0, 12, 0, 0));
        c.setOnClickListener(l);
        K.ripple(c);
        return c;
    }

    static CharSequence num(String big, String small) {
        SpannableStringBuilder b = new SpannableStringBuilder(big);
        if (small != null && !small.isEmpty()) {
            int s = b.length();
            b.append(small);
            b.setSpan(new AbsoluteSizeSpan(13, true), s, b.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            b.setSpan(new android.text.style.ForegroundColorSpan(K.SUBTLE), s, b.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        return b;
    }

    // ------------------------------------------------------------- binding
    private void bindAll() {
        bindVerdict();
        bindHero();
        bindPulse(false);
        bindRecent();
        bindTop();
        bindFeed();
        bindUpdate();
    }

    @Override
    public void onHub(int what) {
        if (root == null) {
            return;
        }
        server.setText(hub.serverName());
        bindVerdict();
        if ((what & (Hub.SESSIONS | Hub.DASH)) != 0) {
            bindHero();
        }
        if ((what & (Hub.DASH | Hub.HEALTH | Hub.STATS)) != 0) {
            bindPulse(false);
        }
        if ((what & Hub.DASH) != 0) {
            bindRecent();
            bindTop();
        }
        if ((what & Hub.ACTIVITY) != 0) {
            bindFeed();
        }
        if (!risen && hub.dash != null) {
            risen = true;
            for (int i = 1; i < col.getChildCount(); i++) {
                K.rise(col.getChildAt(i), i);
            }
        }
    }

    @Override
    public void onTick() {
        tickHero();
        bindPulse(true);
    }

    @Override
    void onShow() {
        bindUpdate();
    }

    /** The verdict, as the web Home says it: the problem first, else "healthy". */
    private void bindVerdict() {
        String name = hub.serverName();
        JSONObject hz = hub.hz, h = hub.health;
        String jf = hz == null ? "" : Fmt.str(hz, "jellyfin_state");
        JSONObject diag = hub.dash == null ? null : hub.dash.optJSONObject("diagnostics");
        String err = diag == null ? "" : Fmt.str(diag, "jellyfin_error");
        int dot = K.OK;
        CharSequence v;
        if ("bad_key".equals(jf) || err.contains("Unauthorized")) {
            v = K.verdict("Jellyfin rejected the API key.", "Set a valid key in Settings.", K.CRIT);
            dot = K.CRIT;
        } else if ("offline".equals(jf) || !err.isEmpty()) {
            v = K.verdict("Jellyfin isn't answering.", "Marquee keeps retrying and fills this in when it's back.", K.CRIT);
            dot = K.CRIT;
        } else if (h != null && ("warn".equals(h.optString("severity")) || "crit".equals(h.optString("severity")))) {
            boolean crit = "crit".equals(h.optString("severity"));
            JSONObject bad = null;
            JSONArray arrays = Api.array(h, "arrays");
            for (int i = 0; i < arrays.length(); i++) {
                JSONObject ar = arrays.optJSONObject(i);
                if (ar != null && h.optString("severity").equals(ar.optString("severity"))) {
                    bad = ar;
                    break;
                }
            }
            if (bad != null && "degraded".equals(bad.optString("status"))) {
                v = K.verdict("Array " + bad.optString("name") + " is degraded.", bad.optInt("active_disks") + " of "
                        + bad.optInt("raid_disks") + " drives in sync. Your files are readable; replace the failed drive soon.", crit ? K.CRIT : K.WARN);
            } else if (bad != null) {
                v = K.verdict("Array " + bad.optString("name") + " is " + bad.optString("status") + ".", h.optString("summary"), crit ? K.CRIT : K.WARN);
            } else {
                v = K.verdict("A drive needs a look.", h.optString("summary"), crit ? K.CRIT : K.WARN);
            }
            dot = crit ? K.CRIT : K.WARN;
        } else {
            int n = watchers();
            String watching = n == 0 ? "Nobody is watching" : n == 1 ? "1 person is watching" : n + " people are watching";
            boolean drives = h != null && (h.optBoolean("md_available") || h.optBoolean("drive_health_available") || Api.array(h, "arrays").length() > 0);
            String pending = hub.seerrPending > 0 ? ", and " + hub.seerrPending + (hub.seerrPending == 1 ? " request is" : " requests are") + " waiting"
                    : ", and nothing needs you";
            v = K.verdict(name + " is healthy.", watching + (drives ? ", the drives are fine" : "") + pending + ".", K.INK);
        }
        if (hub.needsSignIn) {
            // the sign-in screen was closed: say so, never "checking" forever (the strip below has Sign in)
            v = hub.dash == null
                    ? K.verdict("You're signed out.", "Sign in to Marquee to see your server.", K.WARN)
                    : K.verdict("You're signed out.", "What you see is Marquee's last update. Sign in to see it live.", K.WARN);
            dot = K.WARN;
        } else if (hub.dash == null) {
            // no answer yet: never call it healthy
            if (hub.offline != null) {
                v = K.verdict("Can't reach Marquee.", "At home, check this phone is on the same Wi-Fi; away, use Marquee's remote address.", K.WARN);
                dot = K.WARN;
            } else {
                v = K.verdict("Checking " + ("Your server".equals(name) ? "Marquee" : name) + "…", "", K.INK);
                dot = K.SUBTLE;
            }
        } else if (hub.offline != null) {
            // saved data on screen, but no answer now: say so instead of "healthy"
            v = K.verdict("Can't reach Marquee right now.", "What you see is its last update. Pull down to try again.", K.WARN);
            dot = K.WARN;
        }
        verdict.setText(v);
        K.tintDot(statusDot, dot);
        // the small print: version, live feed, last backup
        StringBuilder s = new StringBuilder();
        String ver = hub.jellyfinVersion();
        if (!ver.isEmpty()) {
            s.append("Jellyfin ").append(ver);
        }
        s.append(s.length() > 0 ? " · " : "").append(hub.needsSignIn ? "signed out" : hub.offline != null ? "offline" : hub.liveFeed() ? "live feed on" : "live feed connecting");
        String last = hub.backup == null ? "" : Fmt.str(hub.backup, "last_run");
        if (!last.isEmpty()) {
            s.append(" · backed up ").append(Fmt.ago(last).equals("just now") ? "just now" : Fmt.time(a, last));
        }
        statusText.setText(s.toString());
        logo.setPlaying(hasPlaying());
    }

    private int watchers() {
        java.util.HashSet<String> u = new java.util.HashSet<>();
        for (Hub.Session s : hub.sessions) {
            u.add(s.s("user"));
        }
        return u.size();
    }

    private boolean hasPlaying() {
        for (Hub.Session s : hub.sessions) {
            if (!s.paused) {
                return true;
            }
        }
        return false;
    }

    private Hub.Session focus() {
        List<Hub.Session> l = hub.sessions;
        if (l.isEmpty()) {
            return null;
        }
        for (Hub.Session s : l) {
            if (s.key.equals(focusKey)) {
                return s;
            }
        }
        for (Hub.Session s : l) {
            if (!s.paused) {
                return s;
            }
        }
        return l.get(0);
    }

    private void openFocus() {
        Hub.Session f = focus();
        if (f != null) {
            a.show(MainActivity.LIVE);
            return;
        }
        JSONObject r = newest();
        if (r != null) {
            ItemActivity.open(a, r.optString("id"), null, Fmt.str(r, "poster"));
        }
    }

    private JSONObject newest() {
        JSONArray rec = hub.dash == null ? new JSONArray() : Api.array(hub.dash, "recently_added");
        return rec.length() > 0 ? rec.optJSONObject(0) : null;
    }

    private void bindHero() {
        Hub.Session f = focus();
        String shape;
        if (f == null) {
            JSONObject r = newest();
            shape = "idle|" + (r == null ? (hub.dash == null ? "unknown" : "") : r.optString("id"));
            if (!shape.equals(heroShape)) {
                heroShape = shape;
                heroArt.dim(0.55f);
                K.stopBlink(heroDot);
                heroDot.setVisibility(View.GONE);
                heroCount.setText("");
                if (r != null) {
                    heroArt.load(Fmt.first(Fmt.str(r, "backdrop"), Fmt.str(r, "poster")));
                    heroEyebrow.setText(("Newest on " + hub.serverName()).toUpperCase(java.util.Locale.getDefault()));
                    heroTitle.setText(Fmt.str(r, "name"));
                    heroSub.setText(Fmt.kind(Fmt.str(r, "type")) + (r.optInt("year") > 0 ? " · " + r.optInt("year") : "")
                            + " · added " + Fmt.added(Fmt.str(r, "added")));
                    heroMeta.setText("Nobody is watching right now");
                    hero.setContentDescription("Newest: " + Fmt.str(r, "name") + ". Nobody is watching right now.");
                } else {
                    heroArt.load(null);
                    heroEyebrow.setText("NOW PLAYING");
                    // no answer from Marquee yet: don't claim nobody is watching
                    boolean unknown = hub.dash == null;
                    heroTitle.setText(unknown ? "Nothing yet" : "All quiet");
                    heroSub.setText(unknown ? "What's playing shows here once Marquee answers." : "Nobody is watching right now.");
                    heroMeta.setText("");
                }
            }
            timeBox.setVisibility(View.GONE);
        } else {
            shape = f.key + "|" + f.paused + "|" + hub.sessions.size();
            if (!shape.equals(heroShape)) {
                boolean newItem = !heroShape.startsWith(f.key);
                heroShape = shape;
                heroArt.dim(1f);
                if (newItem) {
                    heroArt.load(Fmt.first(f.s("backdrop"), f.s("poster")));
                }
                heroDot.setVisibility(View.VISIBLE);
                if (f.paused) {
                    K.stopBlink(heroDot);
                    K.tintDot(heroDot, K.SUBTLE);
                    heroEyebrow.setText("PAUSED");
                } else {
                    K.tintDot(heroDot, K.OK);
                    K.blink(heroDot);
                    heroEyebrow.setText("NOW PLAYING");
                }
                int n = hub.sessions.size();
                heroCount.setText(n > 1 ? (hub.sessions.indexOf(f) + 1) + " of " + n : "");
                heroTitle.setText(f.s("show").isEmpty() ? f.s("title") : f.s("show"));
                heroSub.setText(f.s("subtitle"));
                heroMeta.setText(f.s("user") + " on " + Fmt.first(f.s("player"), f.s("device"), f.s("client")) + quality(f));
                hero.setContentDescription((f.paused ? "Paused: " : "Now playing: ") + heroTitle.getText() + ", " + f.s("subtitle")
                        + ". " + heroMeta.getText() + ". Opens Live.");
            }
            timeBox.setVisibility(View.VISIBLE);
            tickHero();
        }
        bindOthers(f);
    }

    static String quality(Hub.Session f) {
        String video = f.s("video");
        String res = "";
        String[] parts = video.split(" ");
        if (parts.length > 0) {
            String last = parts[parts.length - 1];
            if (last.endsWith("p") || last.endsWith("K")) {
                res = last;
            }
        }
        String m = f.j.optBoolean("is_transcode") ? "Transcoding" : "Direct play";
        if ("Direct Stream".equals(f.s("play_method"))) {
            m = "Direct stream";
        }
        return (res.isEmpty() ? "" : " · " + res) + " · " + m;
    }

    private void tickHero() {
        Hub.Session f = focus();
        if (f == null || timeline == null) {
            return;
        }
        timeline.set(f.progress(), f.paused);
        posText.setText(Fmt.clock(f.position()));
        double rem = f.remaining();
        if (f.paused) {
            remText.setText("−" + Fmt.clock(rem) + " · paused");
        } else if (f.runtime > 0) {
            remText.setText("−" + Fmt.clock(rem) + " · ends " + Fmt.time(a, java.time.ZonedDateTime.now().plusSeconds((long) rem)));
        } else {
            remText.setText("");
        }
    }

    private String othersShape = "";

    private void bindOthers(Hub.Session f) {
        StringBuilder sh = new StringBuilder();
        for (Hub.Session s : hub.sessions) {
            if (s != f) {
                sh.append(s.key).append(s.paused).append(';');
            }
        }
        if (sh.toString().equals(othersShape)) {
            return;
        }
        othersShape = sh.toString();
        others.removeAllViews();
        for (final Hub.Session s : hub.sessions) {
            if (s == f) {
                continue;
            }
            LinearLayout r = K.row(a);
            r.setPadding(0, K.dp(12), 0, K.dp(12));
            Poster p = new Poster(a, 32, 48, 4);
            p.load(s.s("poster"));
            r.addView(p);
            LinearLayout t = K.col(a);
            SpannableStringBuilder b = new SpannableStringBuilder();
            K.add(b, Fmt.first(s.s("show"), s.s("title")), K.INK, K.SEMIBOLD);
            K.add(b, " · " + s.s("user") + " on " + Fmt.first(s.s("player"), s.s("device")), K.SUBTLE, K.REGULAR);
            TextView tt = K.text(a, b, 14, K.INK, K.REGULAR);
            K.one(tt);
            t.addView(tt);
            LinearLayout bar = K.row(a);
            Timeline mini = new Timeline(a, 2, false);
            mini.set(s.progress(), s.paused);
            bar.addView(mini, K.lp(K.dp(110), K.dp(6)));
            TextView st = K.mono(a, (s.paused ? "paused" : "playing") + (s.j.optBoolean("is_transcode") ? " · transcoding" : ""), 11, K.SUBTLE);
            bar.addView(st, K.margins(K.lp(K.WRAP, K.WRAP), 8, 0, 0, 0));
            t.addView(bar, K.margins(K.lp(K.MATCH, K.WRAP), 0, 6, 0, 0));
            r.addView(t, K.margins(K.lp(0, K.WRAP, 1f), 14, 0, 8, 0));
            r.addView(K.icon(a, R.drawable.i_chevron, 18, K.FAINT));
            r.setContentDescription(tt.getText() + ", " + st.getText() + ". Show in the hero.");
            r.setOnClickListener(v -> {
                focusKey = s.key;
                bindHero();
                if (scroll != null) {
                    scroll.smoothScrollTo(0, 0);
                }
            });
            K.ripple(r);
            others.addView(r);
            others.addView(K.hairline(a));
        }
    }

    private void bindPulse(boolean tick) {
        if (tpValue == null) {
            return;
        }
        double mbps = hub.mbpsNow();
        tpValue.setText(num(String.format(java.util.Locale.US, "%.1f", mbps), " Mb/s"));
        float[] tp = hub.tp.clone();
        tpBars.set(tp, tick);
        int n = hub.sessions.size(), direct = 0;
        for (Hub.Session s : hub.sessions) {
            if (!s.j.optBoolean("is_transcode")) {
                direct++;
            }
        }
        stValue.setText(num(String.valueOf(n), " · " + direct + " direct"));
        stBars.set(hub.streams.clone(), tick);
        if (tick) {
            return;
        }
        JSONObject ov = hub.dash == null ? null : hub.dash.optJSONObject("overview");
        if (ov != null) {
            if (!counted && ov.optLong("plays") > 0) {
                counted = true;
                K.countUp(plValue, ov.optLong("plays"), Fmt.INT, num("", " · " + Fmt.hours(ov.optLong("secs"))));
            } else {
                plValue.setText(num(Fmt.num(ov.optLong("plays")), " · " + Fmt.hours(ov.optLong("secs"))));
            }
        }
        plBars.set(hub.dailyPlays(28), false);
        bindDrives();
    }

    private void bindDrives() {
        JSONObject h = hub.health;
        if (h == null) {
            drValue.setText("…");
            return;
        }
        JSONArray arrays = Api.array(h, "arrays"), drives = Api.array(h, "drives");
        List<Float> temps = new ArrayList<>();
        List<Integer> cols = new ArrayList<>();
        double max = -1;
        for (int i = 0; i < drives.length(); i++) {
            JSONObject d = drives.optJSONObject(i);
            if (d == null) {
                continue;
            }
            double t = d.isNull("temp_c") ? -1 : d.optDouble("temp_c", -1);
            max = Math.max(max, t);
            temps.add(t < 0 ? 0.25f : (float) Math.max(0.1, Math.min(1, (t - 20) / 40)));
            boolean bad = d.optBoolean("faulty") || "Unhealthy".equals(d.optString("health"));
            boolean warn = "Warning".equals(d.optString("health"));
            cols.add(bad ? K.CRIT : warn ? K.WARN : K.OK);
        }
        float[] v = new float[Math.min(8, temps.size())];
        int[] c = new int[v.length];
        for (int i = 0; i < v.length; i++) {
            v[i] = temps.get(i);
            c[i] = cols.get(i);
        }
        drBars.set(v, c);
        // as wide as its drives, so the status word sits right after the last one
        int want = K.dp(Math.max(1, v.length) * 21);
        if (drBars.getLayoutParams() != null && drBars.getLayoutParams().width != want) {
            drBars.getLayoutParams().width = want;
            drBars.requestLayout();
        }
        String temp = max > 0 ? " · " + Math.round(max) + "°C" : "";
        if (arrays.length() > 0) {
            JSONObject ar = arrays.optJSONObject(0);
            drLabel.setText("Array " + ar.optString("name"));
            drValue.setText(num(ar.optInt("active_disks") + "/" + ar.optInt("raid_disks"), temp));
            String sev = ar.optString("severity");
            drWord.setText(ar.optString("status").isEmpty() ? "" : ar.optString("status").replace("clean", "in sync").replace("active", "in sync"));
            drWord.setTextColor("crit".equals(sev) ? K.CRIT : "warn".equals(sev) ? K.WARN : K.OK);
        } else if (drives.length() > 0) {
            drLabel.setText("Drives");
            drValue.setText(num(String.valueOf(drives.length()), temp));
            String sev = h.optString("severity");
            drWord.setText("crit".equals(sev) ? "failing" : "warn".equals(sev) ? "needs a look" : "healthy");
            drWord.setTextColor("crit".equals(sev) ? K.CRIT : "warn".equals(sev) ? K.WARN : K.OK);
        } else {
            drLabel.setText("Drives");
            drValue.setText("—");
            drWord.setText("not set up");
            drWord.setTextColor(K.SUBTLE);
        }
    }

    private String recentShape = "";

    private void bindRecent() {
        JSONArray rec = hub.dash == null ? new JSONArray() : Api.array(hub.dash, "recently_added");
        String shape = rec.toString().hashCode() + "";
        if (shape.equals(recentShape)) {
            return;
        }
        recentShape = shape;
        recentRail.removeAllViews();
        recentSection.setVisibility(rec.length() == 0 ? View.GONE : View.VISIBLE);
        for (int i = 0; i < rec.length() && i < 14; i++) {
            final JSONObject r = rec.optJSONObject(i);
            if (r == null) {
                continue;
            }
            LinearLayout it = K.col(a);
            final Poster p = new Poster(a, 132, 198, 8);
            p.load(Fmt.str(r, "poster"));
            it.addView(p);
            TextView t = K.text(a, Fmt.str(r, "name"), 14, K.INK, K.SEMIBOLD);
            K.one(t);
            it.addView(t, K.margins(K.lp(K.dp(132), K.WRAP), 0, 10, 0, 0));
            TextView m = K.mono(a, Fmt.kind(Fmt.str(r, "type")) + " · " + Fmt.added(Fmt.str(r, "added")), 11, K.SUBTLE);
            K.one(m);
            it.addView(m, K.margins(K.lp(K.dp(132), K.WRAP), 0, 3, 0, 0));
            it.setContentDescription(Fmt.str(r, "name") + ", " + Fmt.kind(Fmt.str(r, "type")) + ", added " + Fmt.added(Fmt.str(r, "added")));
            it.setOnClickListener(v -> ItemActivity.open(a, r.optString("id"), null, Fmt.str(r, "poster"), p));
            K.pressScale(it);
            recentRail.addView(it, K.margins(K.lp(K.WRAP, K.WRAP), 0, 0, 12, 0));
        }
    }

    private String topShape = "";

    private void bindTop() {
        JSONObject watch = hub.dash == null ? null : hub.dash.optJSONObject("watch");
        List<JSONObject> all = new ArrayList<>();
        if (watch != null) {
            for (String k : new String[]{"most_viewed_series", "most_viewed_movies"}) {
                JSONArray arr = Api.array(watch, k);
                for (int i = 0; i < arr.length(); i++) {
                    JSONObject o = arr.optJSONObject(i);
                    if (o != null) {
                        all.add(o);
                    }
                }
            }
        }
        all.sort((x, y) -> Integer.compare(y.optInt("plays"), x.optInt("plays")));
        String shape = all.toString().hashCode() + "";
        if (shape.equals(topShape)) {
            return;
        }
        topShape = shape;
        topList.removeAllViews();
        topSection.setVisibility(all.isEmpty() ? View.GONE : View.VISIBLE);
        int max = all.isEmpty() ? 1 : Math.max(1, all.get(0).optInt("plays"));
        for (int i = 0; i < all.size() && i < 3; i++) {
            final JSONObject o = all.get(i);
            LinearLayout r = K.row(a);
            r.setPadding(0, K.dp(12), 0, K.dp(12));
            r.addView(K.mono(a, String.format(java.util.Locale.US, "%02d", i + 1), 12, K.SUBTLE), K.lp(K.dp(26), K.WRAP));
            final Poster p = new Poster(a, 44, 66, 4);
            p.load(Fmt.str(o, "image"));
            r.addView(p);
            LinearLayout t = K.col(a);
            TextView tt = K.text(a, Fmt.str(o, "title"), 15, K.INK, K.SEMIBOLD);
            K.one(tt);
            t.addView(tt);
            t.addView(K.mono(a, Fmt.plural(o.optInt("plays"), "play", "plays") + " · " + Fmt.hours(o.optLong("secs")), 12, K.SUBTLE),
                    K.margins(K.lp(K.MATCH, K.WRAP), 0, 3, 0, 0));
            FrameLayout track = new FrameLayout(a);
            track.setBackgroundColor(K.LINE);
            View fill = new View(a);
            fill.setBackgroundColor(K.INK);
            fill.setPivotX(0);
            fill.setScaleX(o.optInt("plays") / (float) max);
            track.addView(fill, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));
            t.addView(track, K.margins(K.lp(K.MATCH, K.dp(2)), 0, 9, 0, 0));
            r.addView(t, K.margins(K.lp(0, K.WRAP, 1f), 14, 0, 0, 0));
            final String id = Fmt.first(Fmt.str(o, "series_id"), Fmt.str(o, "item_id"));
            final boolean series = !Fmt.str(o, "series_id").isEmpty();
            r.setContentDescription((i + 1) + ". " + tt.getText() + ", " + Fmt.plural(o.optInt("plays"), "play", "plays"));
            r.setOnClickListener(v -> ItemActivity.open(a, id, series ? Fmt.str(o, "title") : null, Fmt.str(o, "image"), p));
            K.ripple(r);
            topList.addView(r);
            if (i < 2 && i < all.size() - 1) {
                topList.addView(K.hairline(a));
            }
        }
    }

    private String feedShape = "";

    private void bindFeed() {
        JSONArray rows = hub.activity;
        String shape = rows.length() == 0 ? "" : rows.optJSONObject(0) + "|" + rows.length();
        if (shape.equals(feedShape)) {
            return;
        }
        feedShape = shape;
        feedList.removeAllViews();
        feedSection.setVisibility(rows.length() == 0 ? View.GONE : View.VISIBLE);
        for (int i = 0; i < rows.length() && i < 3; i++) {
            JSONObject r = rows.optJSONObject(i);
            if (r == null) {
                continue;
            }
            feedList.addView(Rows.ledger(a, r, false));
            if (i < 2) {
                feedList.addView(K.hairline(a));
            }
        }
    }

    /**
     * "Marquee 1.1.0 is out" when GitHub has a newer release, and Update: the download's
     * progress, the checks, then Android's install screen (see {@link Updater}).
     */
    private void bindUpdate() {
        if (updateBar == null) {
            return;
        }
        final Updater u = Updater.get();
        u.setListener(this::onUpdater);
        final Updates.Release r = Updates.pending(a);
        Updater.State st = u.state;
        if (r == null && (st == Updater.State.IDLE || st == Updater.State.READY)) {
            updateBar.setVisibility(View.GONE);
            return;
        }
        updateBar.removeAllViews();
        updateBar.setBackground(K.fill(K.SURFACE, 12));
        updateBar.setPadding(K.dp(14), K.dp(6), K.dp(6), K.dp(6));
        boolean bad = st == Updater.State.ERROR;
        updateBar.addView(K.dot(a, bad ? K.WARN : K.SIGNAL, 7, false), K.margins(K.lp(K.dp(7), K.dp(7)), 0, 0, 10, 0));
        String text, action = null;
        View.OnClickListener act = null;
        boolean close = false;
        switch (st) {
            case DOWNLOADING:
                text = "Downloading Marquee " + u.version + (u.percent >= 0 ? " · " + u.percent + "%" : "…");
                break;
            case CHECKING:
                text = "Checking the download…";
                break;
            case NEEDS_PERMISSION:
                text = "Let Marquee install its updates: turn on Allow from this source.";
                action = "Allow";
                act = v -> u.allow(a);
                break;
            case READY:
                text = "Marquee " + u.version + " is ready to install";
                action = "Install";
                act = v -> u.install(a);
                break;
            case ERROR:
                text = u.error;
                if (!u.errorPage.isEmpty()) {
                    final String page = u.errorPage;
                    action = "Releases";
                    act = v -> WebActivity.outside(a, page);
                } else if (r != null) {
                    action = "Try again";
                    act = v -> u.start(a, r);
                }
                close = true;
                break;
            default:
                text = "Marquee " + r.version + " is out";
                action = "Update";
                act = v -> u.start(a, r);
                close = true;
        }
        TextView t = K.text(a, text, bad ? 13 : 14, K.INK, K.MEDIUM);
        if (bad) {
            K.lineHeight(t, 18);
            t.setPadding(0, K.dp(6), 0, K.dp(6));
        }
        updateBar.addView(t, K.lp(0, K.WRAP, 1f));
        if (action != null) {
            TextView go = K.button(a, action, K.QUIET, 0);
            go.setTextColor(K.SIGNAL);
            go.setOnClickListener(act);
            updateBar.addView(go, K.lp(K.WRAP, K.dp(40)));
        }
        if (close) {
            final boolean wasError = bad;
            ImageView x = K.iconButton(a, R.drawable.i_close, "Not now", v -> {
                if (wasError) {
                    u.reset();
                } else {
                    Updates.dismiss(a, r.version);
                    updateBar.setVisibility(View.GONE);
                }
            });
            x.setImageTintList(android.content.res.ColorStateList.valueOf(K.SUBTLE));
            updateBar.addView(x);
        }
        updateBar.setVisibility(View.VISIBLE);
    }

    /** The updater moved on: show it, and open the install screen once it's checked (or allowed). */
    private void onUpdater() {
        Updater u = Updater.get();
        if (u.state == Updater.State.READY && u.takeLaunch()) {
            u.install(a);
        } else if (u.state == Updater.State.NEEDS_PERMISSION && u.canInstall(a)) {
            u.install(a);   // back from Android's settings with installs allowed
        }
        bindUpdate();
    }
}
