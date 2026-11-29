package app.marquee;

import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZonedDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Activity: who watched what, newest first, grouped by day; search and a type filter. */
final class ActivityScreen extends Screen {
    private static final String[] TYPES = {"", "Movie", "Episode", "Audio"};
    private static final String[] TYPE_LABELS = {"All", "Films", "Series", "Music"};

    private TextView sub;
    private EditText search;
    private final TextView[] tabs = new TextView[4];
    private LinearLayout list;
    private TextView more;
    private final List<JSONObject> rows = new ArrayList<>();
    private int type = 0, page = 1, pages = 1, generation = 0;
    private boolean loading = false, loadedOnce = false;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable searchLater = () -> load(true);

    ActivityScreen(MainActivity a) {
        super(a);
    }

    @Override
    View build() {
        RefreshScroll s = page();
        sub = K.mono(a, "", 12, K.SUBTLE);
        col.addView(header("Activity", sub));

        LinearLayout box = K.row(a);
        box.setBackground(K.fill(K.RAISED, 8));
        box.setPadding(K.dp(14), 0, K.dp(4), 0);
        box.addView(K.icon(a, R.drawable.i_search, 18, K.SUBTLE));
        search = new EditText(a);
        search.setHint("Search titles or people");
        search.setHintTextColor(K.SUBTLE);
        search.setTextColor(K.INK);
        search.setTextSize(15);
        search.setTypeface(K.REGULAR);
        search.setBackground(null);
        search.setSingleLine(true);
        search.setImeOptions(EditorInfo.IME_ACTION_SEARCH);
        search.setPadding(K.dp(10), 0, K.dp(10), 0);
        search.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int a1, int b, int c) {
            }

            @Override
            public void onTextChanged(CharSequence s, int a1, int b, int c) {
            }

            @Override
            public void afterTextChanged(Editable e) {
                main.removeCallbacks(searchLater);
                main.postDelayed(searchLater, 450);
            }
        });
        search.setOnEditorActionListener((v, id, ev) -> {
            main.removeCallbacks(searchLater);
            load(true);
            hideKeyboard();
            return true;
        });
        box.addView(search, K.lp(0, K.dp(44), 1f));
        col.addView(box, gutter(20));

        LinearLayout tabRow = K.row(a);
        for (int i = 0; i < 4; i++) {
            final int t = i;
            TextView tv = K.text(a, TYPE_LABELS[i], 14, K.SUBTLE, K.MEDIUM);
            tv.setGravity(Gravity.CENTER);
            tv.setPadding(0, 0, 0, 0);
            tv.setOnClickListener(v -> {
                if (type != t) {
                    type = t;
                    paintTabs();
                    load(true);
                }
            });
            tabs[i] = tv;
            tabRow.addView(tv, K.margins(K.lp(K.WRAP, K.dp(44)), 0, 0, 24, 0));
        }
        LinearLayout tabsBox = K.col(a);
        tabsBox.addView(tabRow);
        tabsBox.addView(K.hairline(a));
        col.addView(tabsBox, gutter(8));
        paintTabs();

        list = K.col(a);
        col.addView(list, K.margins(K.lp(K.MATCH, K.WRAP), 0, 4, 0, 0));
        more = K.button(a, "Show earlier days", K.SECONDARY, 0);
        more.setOnClickListener(v -> loadMore());
        LinearLayout.LayoutParams mp = K.lp(K.WRAP, K.dp(44));
        mp.gravity = Gravity.CENTER_HORIZONTAL;
        mp.topMargin = K.dp(24);
        col.addView(more, mp);
        more.setVisibility(View.GONE);

        // until the first load answers, show what the Hub already has
        JSONArray cached = hub.activity;
        for (int i = 0; i < cached.length(); i++) {
            JSONObject r = cached.optJSONObject(i);
            if (r != null) {
                rows.add(r);
            }
        }
        render();
        bindSub();
        return s;
    }

    private void paintTabs() {
        for (int i = 0; i < 4; i++) {
            boolean on = i == type;
            tabs[i].setTextColor(on ? K.INK : K.SUBTLE);
            tabs[i].setTypeface(on ? K.SEMIBOLD : K.MEDIUM);
            tabs[i].setBackground(on ? underline() : null);
            tabs[i].setSelected(on);
            tabs[i].setContentDescription(TYPE_LABELS[i] + (on ? ", selected" : ""));
        }
    }

    private android.graphics.drawable.Drawable underline() {
        android.graphics.drawable.GradientDrawable g = new android.graphics.drawable.GradientDrawable();
        g.setColor(K.SIGNAL);
        android.graphics.drawable.LayerDrawable l = new android.graphics.drawable.LayerDrawable(new android.graphics.drawable.Drawable[]{g});
        l.setLayerGravity(0, Gravity.BOTTOM | Gravity.FILL_HORIZONTAL);
        l.setLayerHeight(0, K.dp(2));
        return l;
    }

    private void hideKeyboard() {
        InputMethodManager im = (InputMethodManager) a.getSystemService(android.content.Context.INPUT_METHOD_SERVICE);
        if (im != null) {
            im.hideSoftInputFromWindow(search.getWindowToken(), 0);
        }
    }

    @Override
    void onShow() {
        if (!loadedOnce) {
            load(true);
        }
    }

    @Override
    void onHide() {
        hideKeyboard();
    }

    @Override
    public void onHub(int what) {
        bindSub();
        // a stream started or ended: the top of the list changes
        if ((what & Hub.ACTIVITY) != 0 && visible && page == 1 && search.length() == 0 && type == 0 && !loading) {
            load(true);
        }
    }

    private void bindSub() {
        JSONObject ov = hub.dash == null ? null : hub.dash.optJSONObject("overview");
        sub.setText(ov == null ? "who watched what" : Fmt.plural(ov.optLong("plays"), "play", "plays") + " · " + Fmt.hours(ov.optLong("secs")) + " · 30 days");
    }

    @Override
    void onRefresh() {
        a.refreshing(true);
        load(true);
    }

    private void load(final boolean reset) {
        final int gen = ++generation;
        final int want = reset ? 1 : page + 1;
        final String q = search.getText().toString().trim();
        final String t = TYPES[type];
        loading = true;
        if (reset && rows.isEmpty()) {
            a.refreshing(true);
        }
        new Thread(() -> {
            JSONObject res = null;
            String err = null;
            try {
                res = Api.get(a, "/api/activity?page=" + want + "&limit=50&q=" + Uri.encode(q) + "&type=" + Uri.encode(t));
            } catch (Api.ApiException e) {
                err = e.getMessage();
            } catch (Exception e) {
                err = "Can't reach Marquee right now.";
            }
            final JSONObject r = res;
            final String error = err;
            main.post(() -> {
                if (gen != generation) {
                    return;
                }
                loading = false;
                loadedOnce = true;
                a.refreshing(false);
                if (r == null) {
                    if (!rows.isEmpty()) {
                        Notice.show(a, error, K.WARN, 61);
                    }
                    if (rows.isEmpty()) {
                        render();
                    }
                    return;
                }
                if (reset) {
                    rows.clear();
                }
                JSONArray arr = Api.array(r, "rows");
                for (int i = 0; i < arr.length(); i++) {
                    JSONObject o = arr.optJSONObject(i);
                    if (o != null) {
                        rows.add(o);
                    }
                }
                page = r.optInt("page", want);
                pages = r.optInt("pages", 1);
                render();
            });
        }, "marquee-activity").start();
    }

    private void loadMore() {
        if (!loading && page < pages) {
            more.setText("Loading…");
            load(false);
        }
    }

    private void render() {
        list.removeAllViews();
        if (rows.isEmpty()) {
            String q = search == null ? "" : search.getText().toString().trim();
            if (!q.isEmpty() || type != 0) {
                list.addView(empty(a, R.drawable.i_search, "Nothing matches",
                        q.isEmpty() ? "No " + TYPE_LABELS[type].toLowerCase() + " played yet." : "No plays of “" + q + "”. Try part of a title or a name."));
            } else {
                list.addView(empty(a, R.drawable.i_activity, loadedOnce ? "No plays yet" : "Loading activity…",
                        "Everything anyone watches shows up here, newest first, grouped by day."));
            }
            more.setVisibility(View.GONE);
            return;
        }
        Map<LocalDate, List<JSONObject>> days = new LinkedHashMap<>();
        for (JSONObject r : rows) {
            ZonedDateTime t = Fmt.local(Fmt.str(r, "started_at"));
            LocalDate d = t == null ? LocalDate.MIN : t.toLocalDate();
            List<JSONObject> l = days.get(d);
            if (l == null) {
                l = new ArrayList<>();
                days.put(d, l);
            }
            l.add(r);
        }
        LocalDate today = LocalDate.now();
        for (Map.Entry<LocalDate, List<JSONObject>> e : days.entrySet()) {
            LinearLayout sec = K.col(a);
            LinearLayout head = K.row(a);
            head.setGravity(Gravity.BOTTOM);
            TextView dt = K.text(a, e.getKey().equals(LocalDate.MIN) ? "Earlier" : Fmt.day(e.getKey()), 20, K.INK, K.SEMIBOLD);
            dt.setLetterSpacing(-0.02f);
            dt.setAccessibilityHeading(true);
            head.addView(dt, K.lp(0, K.WRAP, 1f));
            long secs = 0;
            for (JSONObject r : e.getValue()) {
                secs += r.optLong("played_seconds");
            }
            head.addView(K.mono(a, Fmt.plural(e.getValue().size(), "play", "plays") + " · " + Fmt.span(secs), 12, K.SUBTLE));
            sec.addView(head);
            if (e.getKey().equals(today) && type == 0 && search.length() == 0) {
                sec.addView(hours(e.getValue()), K.margins(K.lp(K.MATCH, K.WRAP), 0, 12, 0, 4));
            }
            List<JSONObject> l = e.getValue();
            for (int i = 0; i < l.size(); i++) {
                sec.addView(Rows.ledger(a, l.get(i), true));
                if (i < l.size() - 1) {
                    LinearLayout.LayoutParams hp = K.lp(K.MATCH, Math.max(1, K.dp(1)));
                    hp.leftMargin = K.dp(android.text.format.DateFormat.is24HourFormat(a) ? 65 : 85);
                    View hl = K.hairline(a);
                    sec.addView(hl, hp);
                }
            }
            list.addView(sec, gutter(28));
        }
        more.setText("Show earlier days");
        more.setVisibility(page < pages ? View.VISIBLE : View.GONE);
    }

    /** Today's plays by hour, the current hour in cyan. */
    private View hours(List<JSONObject> today) {
        float[] v = new float[24];
        for (JSONObject r : today) {
            ZonedDateTime t = Fmt.local(Fmt.str(r, "started_at"));
            if (t != null) {
                v[t.getHour()] += 1;
            }
        }
        int now = LocalTime.now().getHour();
        int[] c = new int[24];
        for (int i = 0; i < 24; i++) {
            c[i] = i == now ? K.SIGNAL : v[i] > 0 ? K.BAR_RECENT : K.LINE;
            if (v[i] == 0) {
                v[i] = 0.0001f;
            }
        }
        LinearLayout box = K.col(a);
        PulseBars b = new PulseBars(a, 24, 11, 3).fit();
        b.set(v, c);
        box.addView(b, K.lp(K.MATCH, K.dp(28)));
        LinearLayout axis = K.row(a);
        String[] ticks = {"00", "06", "12", "18", "23"};
        for (int i = 0; i < ticks.length; i++) {
            TextView t = K.mono(a, ticks[i], 10, K.SUBTLE);
            axis.addView(t);
            if (i < ticks.length - 1) {
                axis.addView(K.grow(a));
            }
        }
        box.addView(axis, K.margins(K.lp(K.MATCH, K.WRAP), 0, 6, 0, 0));
        box.setContentDescription(today.size() + " plays today");
        return box;
    }
}
