package app.marquee;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Everything the native screens show, in one place: the last-known data (kept
 * on disk so the app opens instantly), the live session feed (/api/live/stream)
 * that moves the play-heads, and a one-second sampler for the pulse bars.
 */
final class Hub {
    interface Listener {
        void onHub(int what);

        default void onTick() {
        }
    }

    static final int SESSIONS = 1, DASH = 2, HEALTH = 4, ACTIVITY = 8, STATS = 16, AUTH = 32, SERVICES = 64,
            DISCORD = 128, STATE = 256;

    /** One stream, with a play-head that keeps moving between updates. */
    static final class Session {
        final JSONObject j;
        final String key;
        final double pos, runtime;
        final boolean paused;
        final long at;

        Session(JSONObject j, long at) {
            this.j = j;
            this.key = Fmt.first(j.optString("session_id"), j.optString("id")) + "|" + j.optString("user");
            this.pos = Fmt.clock(j.optString("position_h"));
            this.runtime = Fmt.clock(j.optString("runtime_h"));
            this.paused = j.optBoolean("is_paused");
            this.at = at;
        }

        double position() {
            if (paused) {
                return pos;
            }
            double p = pos + (SystemClock.elapsedRealtime() - at) / 1000.0;
            return runtime > 0 ? Math.min(p, runtime) : p;
        }

        float progress() {
            if (runtime > 0) {
                return (float) Math.max(0, Math.min(1, position() / runtime));
            }
            return Math.max(0, Math.min(100, j.optInt("percent"))) / 100f;
        }

        double remaining() {
            return Math.max(0, runtime - position());
        }

        double mbps() {
            double v = j.optDouble("bitrate_mbps", 0);
            if (v <= 0) {
                try {
                    v = Double.parseDouble(j.optString("bitrate", "0").split(" ")[0]);
                } catch (NumberFormatException e) {
                    v = 0;
                }
            }
            return v;
        }

        String s(String k) {
            return Fmt.str(j, k);
        }
    }

    private static Hub hub;

    static synchronized Hub get(Context c) {
        if (hub == null) {
            hub = new Hub(c.getApplicationContext());
        }
        return hub;
    }

    private final Context app;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService pool = Executors.newFixedThreadPool(4);
    private final List<Listener> listeners = new CopyOnWriteArrayList<>();
    private final SharedPreferences store;

    // the data
    JSONObject dash, health, hz, sys, stats, backup, discord, libraries;
    JSONArray activity = new JSONArray(), panels = new JSONArray(), channels = new JSONArray();
    List<Session> sessions = new ArrayList<>();
    String mode = "";
    int seerrPending = 0;
    boolean needsSignIn = false;
    String offline = null;  // why Marquee can't be reached, in plain words
    long refreshedAt = 0;

    // one sample per second for the pulse bars (oldest first)
    static final int SAMPLES = 60;
    final float[] tp = new float[SAMPLES], streams = new float[SAMPLES];
    private int samples = 0;

    private volatile boolean running = false;
    private volatile HttpURLConnection sse;
    private volatile boolean sseLive = false;
    private final AtomicInteger loading = new AtomicInteger();

    private Hub(Context app) {
        this.app = app;
        store = app.getSharedPreferences("hub", Context.MODE_PRIVATE);
        dash = load("dash");
        health = load("health");
        hz = load("hz");
        sys = load("sys");
        stats = load("stats");
        backup = load("backup");
        discord = load("discord");
        libraries = load("libraries");
        JSONObject a = load("activity");
        if (a != null) {
            activity = a.optJSONArray("rows") == null ? new JSONArray() : a.optJSONArray("rows");
        }
        JSONObject p = load("panels");
        if (p != null) {
            panels = p.optJSONArray("rows") == null ? new JSONArray() : p.optJSONArray("rows");
        }
    }

    private JSONObject load(String k) {
        String s = store.getString(k, null);
        if (s == null) {
            return null;
        }
        try {
            return new JSONObject(s);
        } catch (Exception e) {
            return null;
        }
    }

    private void save(String k, JSONObject o) {
        if (o != null) {
            store.edit().putString(k, o.toString()).apply();
        }
    }

    /** Forget everything (another server, or signed out). */
    void clear() {
        store.edit().clear().apply();
        dash = health = hz = sys = stats = backup = discord = libraries = null;
        activity = new JSONArray();
        panels = new JSONArray();
        sessions = new ArrayList<>();
        samples = 0;
    }

    void listen(Listener l) {
        if (!listeners.contains(l)) {
            listeners.add(l);
        }
    }

    void unlisten(Listener l) {
        listeners.remove(l);
    }

    private void emit(final int what) {
        main.post(() -> {
            for (Listener l : listeners) {
                l.onHub(what);
            }
        });
    }

    boolean loading() {
        return loading.get() > 0;
    }

    // ------------------------------------------------------------ lifecycle
    /** The app is on screen: load, start the live feed and the one-second clock. */
    void start() {
        if (running) {
            return;
        }
        running = true;
        refreshAll(null);
        new Thread(this::sseLoop, "marquee-live").start();
        main.removeCallbacks(tick);
        main.postDelayed(tick, 1000);
    }

    void stop() {
        running = false;
        main.removeCallbacks(tick);
        HttpURLConnection c = sse;
        if (c != null) {
            pool.execute(c::disconnect);
        }
    }

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            if (!running) {
                return;
            }
            double sum = 0;
            int n = 0;
            for (Session s : sessions) {
                if (!s.paused) {
                    sum += s.mbps();
                }
                n++;
            }
            System.arraycopy(tp, 1, tp, 0, SAMPLES - 1);
            System.arraycopy(streams, 1, streams, 0, SAMPLES - 1);
            tp[SAMPLES - 1] = (float) sum;
            streams[SAMPLES - 1] = n;
            samples = Math.min(SAMPLES, samples + 1);
            for (Listener l : listeners) {
                l.onTick();
            }
            main.postDelayed(this, 1000);
        }
    };

    int samples() {
        return samples;
    }

    double mbpsNow() {
        double sum = 0;
        for (Session s : sessions) {
            if (!s.paused) {
                sum += s.mbps();
            }
        }
        return sum;
    }

    // ------------------------------------------------------------- fetching
    interface Job {
        void run() throws IOException;
    }

    private void job(final int what, final Job j, final Runnable after) {
        loading.incrementAndGet();
        emit(STATE);
        pool.execute(() -> {
            try {
                j.run();
                offline = null;
                if (needsSignIn) {
                    needsSignIn = false;
                    emit(AUTH);
                }
            } catch (Api.ApiException e) {
                if (e.code == 401 && !needsSignIn) {
                    needsSignIn = true;
                    emit(AUTH);
                }
            } catch (IOException e) {
                offline = "Can't reach Marquee at " + Prefs.baseUrl(app) + ".";
            } catch (Exception ignored) {
                // a shape we didn't expect: keep the last good data
            } finally {
                refreshedAt = System.currentTimeMillis();
                loading.decrementAndGet();
                emit(what | STATE);
                if (after != null) {
                    main.post(after);
                }
            }
        });
    }

    /** Everything at once (pull to refresh, app start). done runs when all of it has answered. */
    void refreshAll(final Runnable done) {
        final AtomicInteger left = new AtomicInteger(8);
        Runnable one = () -> {
            if (left.decrementAndGet() == 0 && done != null) {
                done.run();
            }
        };
        job(DASH | SESSIONS, () -> {
            JSONObject d = Api.get(app, "/api/dashboard?days=30");
            dash = d;
            save("dash", d);
            if (!sseLive) {
                setSessions(Api.array(d, "sessions"));
            }
        }, one);
        job(SERVICES, () -> {
            JSONObject h = Api.get(app, "/api/healthz");
            hz = h;
            save("hz", h);
            if (h.optBoolean("seerr_configured")) {
                JSONObject so = Api.get(app, "/api/seerr/overview");
                int n = 0;
                JSONArray reqs = Api.array(so, "requests");
                for (int i = 0; i < reqs.length(); i++) {
                    JSONObject r = reqs.optJSONObject(i);
                    if (r != null && r.optInt("status") == 1) {
                        n++;
                    }
                }
                seerrPending = n;
            } else {
                seerrPending = 0;
            }
            JSONObject s = Api.get(app, "/api/jellyfin/system");
            if (s.length() > 0) {
                sys = s;
                save("sys", s);
            }
            JSONObject b = Api.get(app, "/api/backup/files");
            backup = b;
            save("backup", b);
        }, one);
        job(HEALTH, () -> {
            try {
                JSONObject h = Api.get(app, "/api/storage/health");
                health = h;
                save("health", h);
            } catch (Api.ApiException e) {
                if (e.code == 401) {
                    throw e;
                }
                health = new JSONObject(); // no drive monitor on this install
            }
        }, one);
        job(STATS, () -> {
            JSONObject s = Api.get(app, "/api/statistics?days=30");
            stats = s;
            save("stats", s);
        }, one);
        job(ACTIVITY, this::fetchActivity, one);
        job(DISCORD, this::fetchDiscord, one);
        job(0, () -> {
            JSONObject l = Api.get(app, "/api/libraries");
            libraries = l;
            save("libraries", l);
        }, one);
        job(0, () -> {
        }, one);
    }

    void refreshActivity() {
        job(ACTIVITY, this::fetchActivity, null);
    }

    void refreshDiscord(Runnable done) {
        job(DISCORD, this::fetchDiscord, done);
    }

    void refreshHealth() {
        job(HEALTH | SERVICES, () -> {
            JSONObject h = Api.get(app, "/api/storage/health");
            health = h;
            save("health", h);
            JSONObject b = Api.get(app, "/api/backup/files");
            backup = b;
            save("backup", b);
        }, null);
    }

    private void fetchActivity() throws IOException {
        JSONObject a = Api.get(app, "/api/activity?page=1&limit=40");
        activity = Api.array(a, "rows");
        try {
            save("activity", new JSONObject().put("rows", activity));
        } catch (org.json.JSONException ignored) {
            // can't happen
        }
    }

    private void fetchDiscord() throws IOException {
        JSONObject d = Api.get(app, "/api/discord/overview");
        discord = d;
        save("discord", d);
        panels = Api.getArray(app, "/api/panels");
        try {
            save("panels", new JSONObject().put("rows", panels));
        } catch (org.json.JSONException ignored) {
            // can't happen
        }
        if (d.optBoolean("ready")) {
            channels = Api.getArray(app, "/api/channels");
        }
    }

    // ---------------------------------------------------------- live feed
    private void setSessions(JSONArray arr) {
        final long now = SystemClock.elapsedRealtime();
        final List<Session> list = new ArrayList<>();
        for (int i = 0; i < arr.length(); i++) {
            JSONObject o = arr.optJSONObject(i);
            if (o != null) {
                list.add(new Session(o, now));
            }
        }
        main.post(() -> {
            boolean changed = keys(list).equals(keys(sessions)) ? false : true;
            sessions = list;
            for (Listener l : listeners) {
                l.onHub(SESSIONS);
            }
            if (changed) {
                // a stream started or ended: activity and the dashboard follow
                refreshActivity();
            }
        });
    }

    private static String keys(List<Session> l) {
        StringBuilder b = new StringBuilder();
        for (Session s : l) {
            b.append(s.key).append(',');
        }
        return b.toString();
    }

    private void sseLoop() {
        long backoff = 2000;
        while (running) {
            HttpURLConnection conn = null;
            try {
                conn = Api.stream(app, "/api/live/stream");
                sse = conn;
                int code = conn.getResponseCode();
                if (code == 401) {
                    if (!needsSignIn) {
                        needsSignIn = true;
                        emit(AUTH);
                    }
                    throw new IOException("sign in");
                }
                if (code != 200) {
                    throw new IOException("HTTP " + code);
                }
                BufferedReader r = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8));
                String line, event = null;
                StringBuilder data = new StringBuilder();
                sseLive = true;
                backoff = 2000;
                while (running && (line = r.readLine()) != null) {
                    if (line.isEmpty()) {
                        if ("sessions".equals(event) && data.length() > 0) {
                            try {
                                JSONObject o = new JSONObject(data.toString());
                                mode = o.optString("mode", mode);
                                setSessions(Api.array(o, "sessions"));
                            } catch (Exception ignored) {
                                // a broken event: wait for the next
                            }
                        }
                        event = null;
                        data.setLength(0);
                    } else if (line.startsWith("event:")) {
                        event = line.substring(6).trim();
                    } else if (line.startsWith("data:")) {
                        data.append(line.substring(5).trim());
                    }
                }
            } catch (Exception e) {
                // dropped: try again shortly
            } finally {
                sseLive = false;
                sse = null;
                if (conn != null) {
                    conn.disconnect();
                }
            }
            if (!running) {
                break;
            }
            try {
                Thread.sleep(backoff);
            } catch (InterruptedException e) {
                break;
            }
            backoff = Math.min(30000, backoff * 2);
        }
    }

    boolean liveFeed() {
        return sseLive;
    }

    // ------------------------------------------------------------- helpers
    String serverName() {
        String n = sys == null ? "" : sys.optString("ServerName", "");
        return n.isEmpty() ? "Your server" : n;
    }

    String jellyfinVersion() {
        String v = sys == null ? "" : sys.optString("Version", "");
        String[] p = v.split("\\.");
        return p.length >= 2 ? p[0] + "." + p[1] : v;
    }

    /** The first live session for this item (or series), if someone is watching it. */
    Session watching(String itemId, String name) {
        for (Session s : sessions) {
            if (itemId != null && itemId.equals(s.s("id"))) {
                return s;
            }
            if (name != null && !name.isEmpty() && name.equals(s.s("series"))) {
                return s;
            }
        }
        return null;
    }

    /** Daily plays for the last n days (oldest first), summed over libraries. */
    float[] dailyPlays(int n) {
        float[] out = new float[n];
        if (stats == null) {
            return out;
        }
        JSONObject daily = stats.optJSONObject("count") == null ? null : stats.optJSONObject("count").optJSONObject("daily");
        if (daily == null) {
            return out;
        }
        java.util.Iterator<String> it = daily.keys();
        while (it.hasNext()) {
            JSONArray a = daily.optJSONArray(it.next());
            if (a == null) {
                continue;
            }
            int len = a.length();
            for (int i = 0; i < n && i < len; i++) {
                out[n - 1 - i] += (float) a.optDouble(len - 1 - i, 0);
            }
        }
        return out;
    }

    /** Runs an action (scan, backup, push…) off the main thread; done gets null or the error in plain words. */
    void act(final Job j, final java.util.function.Consumer<String> done) {
        pool.execute(() -> {
            String err = null;
            try {
                j.run();
            } catch (Api.ApiException e) {
                err = e.code == 401 ? "Sign in again to do that." : e.getMessage();
            } catch (IOException e) {
                err = "Can't reach Marquee right now.";
            } catch (Exception e) {
                err = "That didn't work.";
            }
            final String m = err;
            main.post(() -> done.accept(m));
        });
    }

    Context context() {
        return app;
    }
}
