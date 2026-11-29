package app.marquee;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** The library: pick a library, search it, and scroll its posters (more load as you go). */
public class LibraryActivity extends Activity {
    private final Handler main = new Handler(Looper.getMainLooper());
    private LinearLayout col, tabsRow, grid;
    private TextView sub, statTitles, statSize, statPlays;
    private EditText search;
    private ScrollView scroll;
    private final List<JSONObject> libs = new ArrayList<>();
    private String lib = "";
    private int page = 0, pages = 1, generation = 0, filled = 0;
    private boolean loading = false;
    private LinearLayout openRow;
    private SharedPreferences prefs;
    private final Runnable searchLater = () -> reload();

    static void open(Activity a) {
        a.startActivity(new Intent(a, LibraryActivity.class));
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        K.init(this);
        Ui.edgeToEdgeWindow(this);
        prefs = getSharedPreferences("marquee", MODE_PRIVATE);
        lib = prefs.getString("library", "");
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(K.GROUND);
        scroll = new ScrollView(this);
        scroll.setDefaultFocusHighlightEnabled(false);
        scroll.setVerticalScrollBarEnabled(false);
        col = K.col(this);
        scroll.addView(col);
        root.addView(scroll, new FrameLayout.LayoutParams(K.MATCH, K.MATCH));
        final View scrim = new View(this);
        scrim.setBackgroundColor(0xF20B0C0F);
        root.addView(scrim, new FrameLayout.LayoutParams(K.MATCH, 0, Gravity.TOP));
        setContentView(root);
        build();
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            int top, bottom;
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                top = i.top;
                bottom = i.bottom;
            } else {
                top = insets.getSystemWindowInsetTop();
                bottom = insets.getSystemWindowInsetBottom();
            }
            col.setPadding(0, top, 0, bottom + K.dp(32));
            scrim.getLayoutParams().height = top;
            scrim.requestLayout();
            return insets;
        });
        scroll.setOnScrollChangeListener((v, x, y, ox, oy) -> {
            if (!loading && page < pages && y + scroll.getHeight() > col.getHeight() - K.dp(800)) {
                loadPage();
            }
        });
        JSONObject cached = Hub.get(this).libraries;
        if (cached != null) {
            setLibraries(cached);
        }
        new Thread(() -> {
            try {
                JSONObject l = Api.get(this, "/api/libraries");
                runOnUiThread(() -> setLibraries(l));
            } catch (Exception e) {
                runOnUiThread(() -> {
                    if (libs.isEmpty()) {
                        grid.removeAllViews();
                        grid.addView(Screen.empty(this, R.drawable.i_library, "Can't load the library",
                                "Marquee didn't answer. Check the connection and pull back in."));
                    }
                });
            }
        }, "marquee-libraries").start();
    }

    private void build() {
        LinearLayout h = K.row(this);
        h.setPadding(K.dp(8), K.dp(10), K.dp(12), 0);
        h.addView(K.iconButton(this, R.drawable.i_back, "Back", v -> finish()));
        LinearLayout t = K.col(this);
        TextView tt = K.pageTitle(this, "Library");
        tt.setAccessibilityHeading(true);
        t.addView(tt);
        sub = K.mono(this, "", 12, K.SUBTLE);
        t.addView(sub, K.margins(K.lp(K.WRAP, K.WRAP), 0, 6, 0, 0));
        h.addView(t, K.margins(K.lp(0, K.WRAP, 1f), 4, 0, 0, 0));
        col.addView(h);

        HorizontalScrollView hs = new HorizontalScrollView(this);

        hs.setDefaultFocusHighlightEnabled(false);
        hs.setHorizontalScrollBarEnabled(false);
        tabsRow = K.row(this);
        hs.addView(tabsRow);
        LinearLayout tabsBox = K.col(this);
        tabsBox.addView(hs);
        tabsBox.addView(K.hairline(this));
        col.addView(tabsBox, Screen.gutter(18));

        LinearLayout stats = K.row(this);
        statTitles = stat(stats, "titles", false);
        statSize = stat(stats, "on disk", true);
        statPlays = stat(stats, "plays ever", true);
        LinearLayout sbox = K.col(this);
        sbox.addView(stats);
        sbox.addView(K.hairline(this));
        col.addView(sbox, Screen.gutter(0));

        LinearLayout box = K.row(this);
        box.setBackground(K.fill(K.RAISED, 8));
        box.setPadding(K.dp(14), 0, K.dp(4), 0);
        box.addView(K.icon(this, R.drawable.i_search, 18, K.SUBTLE));
        search = new EditText(this);
        search.setHint("Search");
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
            public void beforeTextChanged(CharSequence s, int a, int b, int c) {
            }

            @Override
            public void onTextChanged(CharSequence s, int a, int b, int c) {
            }

            @Override
            public void afterTextChanged(Editable e) {
                main.removeCallbacks(searchLater);
                main.postDelayed(searchLater, 400);
            }
        });
        box.addView(search, K.lp(0, K.dp(44), 1f));
        col.addView(box, Screen.gutter(16));

        grid = K.col(this);
        col.addView(grid, Screen.gutter(20));
        skeleton(6);
    }

    private TextView stat(LinearLayout row, String label, boolean left) {
        if (left) {
            View line = new View(this);
            line.setBackgroundColor(K.LINE);
            row.addView(line, K.lp(Math.max(1, K.dp(1)), K.MATCH));
        }
        LinearLayout c = K.col(this);
        c.setPadding(left ? K.dp(12) : 0, K.dp(14), K.dp(12), K.dp(14));
        TextView v = K.mono(this, "—", 20, K.INK);
        c.addView(v);
        c.addView(K.text(this, label, 12, K.SUBTLE, K.REGULAR), K.margins(K.lp(K.WRAP, K.WRAP), 0, 4, 0, 0));
        row.addView(c, K.lp(0, K.WRAP, 1f));
        return v;
    }

    private static long count(JSONObject l) {
        if (l.has("series") && l.optLong("series") > 0) {
            return l.optLong("series");
        }
        return Math.max(l.optLong("files"), l.optLong("count"));
    }

    private void setLibraries(JSONObject data) {
        libs.clear();
        JSONArray arr = Api.array(data, "libraries");
        for (int i = 0; i < arr.length(); i++) {
            JSONObject l = arr.optJSONObject(i);
            if (l != null && l.optBoolean("tracked", true)) {
                libs.add(l);
            }
        }
        String synced = Fmt.str(data, "synced_at");
        sub.setText(Fmt.plural(libs.size(), "library", "libraries") + (synced.isEmpty() ? "" : " · synced " + Fmt.ago(synced)));
        boolean found = false;
        for (JSONObject l : libs) {
            if (l.optString("name").equals(lib)) {
                found = true;
            }
        }
        if (!found) {
            lib = libs.isEmpty() ? "" : libs.get(0).optString("name");
        }
        tabsRow.removeAllViews();
        for (final JSONObject l : libs) {
            final String name = l.optString("name");
            android.text.SpannableStringBuilder b = new android.text.SpannableStringBuilder(name + " ");
            long n = count(l);
            if (n > 0) {
                K.add(b, Fmt.num(n), K.SUBTLE, K.MONO);
            }
            TextView t = K.text(this, b, 14, K.SUBTLE, K.MEDIUM);
            t.setGravity(Gravity.CENTER);
            t.setTag(name);
            t.setOnClickListener(v -> {
                if (!name.equals(lib)) {
                    lib = name;
                    prefs.edit().putString("library", lib).apply();
                    paintTabs();
                    shownLib = lib;
                    reload();
                }
            });
            tabsRow.addView(t, K.margins(K.lp(K.WRAP, K.dp(44)), 0, 0, 22, 0));
        }
        paintTabs();
        if (libs.isEmpty()) {
            grid.removeAllViews();
            grid.addView(Screen.empty(this, R.drawable.i_library, "No libraries yet",
                    "Once Marquee has synced with Jellyfin, every library shows up here."));
            return;
        }
        // fresh counts for the library already showing: keep its posters
        if (!lib.equals(shownLib) || filled == 0 && !loading) {
            shownLib = lib;
            reload();
        }
    }

    private String shownLib = null;

    private void paintTabs() {
        for (int i = 0; i < tabsRow.getChildCount(); i++) {
            TextView t = (TextView) tabsRow.getChildAt(i);
            boolean on = lib.equals(t.getTag());
            t.setTextColor(on ? K.INK : K.SUBTLE);
            t.setTypeface(on ? K.SEMIBOLD : K.MEDIUM);
            android.graphics.drawable.GradientDrawable g = new android.graphics.drawable.GradientDrawable();
            g.setColor(K.SIGNAL);
            android.graphics.drawable.LayerDrawable ld = new android.graphics.drawable.LayerDrawable(new android.graphics.drawable.Drawable[]{g});
            ld.setLayerGravity(0, Gravity.BOTTOM | Gravity.FILL_HORIZONTAL);
            ld.setLayerHeight(0, K.dp(2));
            t.setBackground(on ? ld : null);
            t.setSelected(on);
        }
        for (JSONObject l : libs) {
            if (l.optString("name").equals(lib)) {
                long n = count(l);
                statTitles.setText(n > 0 ? Fmt.num(n) : "—");
                statSize.setText(l.optLong("size") > 0 ? HomeScreen.num(Fmt.bytes(l.optLong("size")).split(" ")[0], " " + Fmt.bytes(l.optLong("size")).split(" ")[1]) : "—");
                statPlays.setText(Fmt.num(l.optLong("plays")));
                search.setHint("Search " + lib);
            }
        }
    }

    private void reload() {
        generation++;
        loading = false; // an answer still on its way belongs to the old generation and is dropped
        page = 0;
        pages = 1;
        filled = 0;
        openRow = null;
        slot = 3;
        grid.removeAllViews();
        skeleton(6);
        loadPage();
    }

    private void skeleton(int n) {
        LinearLayout row = null;
        for (int i = 0; i < n; i++) {
            if (i % 3 == 0) {
                row = K.row(this);
                row.setGravity(Gravity.TOP);
                row.setTag("skeleton");
                grid.addView(row, K.margins(K.lp(K.MATCH, K.WRAP), 0, 0, 0, 22));
            }
            LinearLayout c = K.col(this);
            View p = new View(this);
            p.setBackground(K.fill(0xFF15181E, 8));
            c.addView(p, K.lp(K.MATCH, K.dp(160)));
            View l = new View(this);
            l.setBackground(K.fill(0xFF15181E, 3));
            c.addView(l, K.margins(K.lp(K.dp(70), K.dp(10)), 0, 12, 0, 0));
            row.addView(c, K.margins(K.lp(0, K.WRAP, 1f), i % 3 == 0 ? 0 : 6, 0, i % 3 == 2 ? 0 : 6, 0));
        }
    }

    private void clearSkeleton() {
        for (int i = grid.getChildCount() - 1; i >= 0; i--) {
            if ("skeleton".equals(grid.getChildAt(i).getTag())) {
                grid.removeViewAt(i);
            }
        }
    }

    private void loadPage() {
        if (lib.isEmpty() || loading) {
            return;
        }
        loading = true;
        final int gen = generation;
        final int want = page + 1;
        final String q = search.getText().toString().trim();
        final String name = lib;
        new Thread(() -> {
            JSONObject res = null;
            try {
                res = Api.get(this, "/api/library/items?name=" + Uri.encode(name) + "&page=" + want + "&q=" + Uri.encode(q));
            } catch (Exception ignored) {
                // shown below
            }
            final JSONObject r = res;
            runOnUiThread(() -> {
                if (gen != generation) {
                    return;
                }
                loading = false;
                clearSkeleton();
                if (r == null) {
                    if (filled == 0) {
                        grid.addView(Screen.empty(this, R.drawable.i_library, "Can't load " + name, "Marquee didn't answer. Try again in a moment."));
                    }
                    return;
                }
                page = r.optInt("page", want);
                pages = r.optInt("pages", 1);
                JSONArray items = Api.array(r, "items");
                for (int i = 0; i < items.length(); i++) {
                    add(items.optJSONObject(i));
                }
                if (filled == 0) {
                    grid.addView(Screen.empty(this, R.drawable.i_search, q.isEmpty() ? "Nothing in " + name + " yet" : "Nothing matches “" + q + "”",
                            q.isEmpty() ? "Titles show up once Jellyfin has scanned them." : "Try part of the title."));
                } else if (page < pages) {
                    skeleton(3);
                }
            });
        }, "marquee-library").start();
    }

    private void add(final JSONObject it) {
        if (it == null) {
            return;
        }
        if (openRow == null || slot >= 3) {
            openRow = K.row(this);
            openRow.setGravity(Gravity.TOP);
            grid.addView(openRow, K.margins(K.lp(K.MATCH, K.WRAP), 0, 0, 0, 22));
            for (int i = 0; i < 3; i++) {
                openRow.addView(new FrameLayout(this), K.margins(K.lp(0, K.WRAP, 1f), i == 0 ? 0 : 6, 0, i == 2 ? 0 : 6, 0));
            }
            slot = 0;
        }
        FrameLayout cell = (FrameLayout) openRow.getChildAt(slot++);
        LinearLayout c = K.col(this);
        final Poster p = new Poster(this, 8);
        p.load(it.optString("poster"));
        c.addView(p, K.lp(K.MATCH, K.WRAP));
        TextView t = K.text(this, it.optString("name"), 13, K.INK, K.SEMIBOLD);
        K.one(t);
        c.addView(t, K.margins(K.lp(K.MATCH, K.WRAP), 0, 8, 0, 0));
        int plays = it.optInt("plays");
        int year = it.optInt("year");
        String meta = (year > 0 ? String.valueOf(year) : "") + (plays > 0 ? (year > 0 ? " · " : "") + Fmt.plural(plays, "play", "plays") : "");
        TextView m = K.mono(this, meta, 11, K.SUBTLE);
        K.one(m);
        c.addView(m, K.margins(K.lp(K.MATCH, K.WRAP), 0, 3, 0, 0));
        c.setContentDescription(it.optString("name") + (meta.isEmpty() ? "" : ", " + meta));
        c.setOnClickListener(v -> ItemActivity.open(this, it.optString("id"), "Series".equals(it.optString("type")) ? it.optString("name") : null,
                it.optString("poster"), p));
        K.pressScale(c);
        cell.addView(c, new FrameLayout.LayoutParams(K.MATCH, K.WRAP));
        filled++;
    }

    private int slot = 3;
}
