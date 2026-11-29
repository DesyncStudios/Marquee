package app.marquee;

import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.view.Gravity;
import android.view.View;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * The Discord tab: what you need away from your PC. Is the bot online,
 * refresh everything, each panel's switch and Push, a quick announcement,
 * and a test of the drive alerts. Designing embeds stays on the PC.
 */
final class DiscordScreen extends Screen {
    private TextView sub, verdict;
    private View dot;
    private TextView pushAll, pushAllNote;
    private LinearLayout fixBox, panelList, alertsBox;
    private EditText title, message;
    private TextView channel, post, postNote;
    private String channelId = "";
    private String panelsShape = "";
    private boolean pushingAll = false;
    private final SharedPreferences prefs;

    DiscordScreen(MainActivity a) {
        super(a);
        prefs = a.getSharedPreferences("marquee", android.content.Context.MODE_PRIVATE);
        channelId = prefs.getString("announce_channel", "");
    }

    @Override
    View build() {
        RefreshScroll s = page();
        dot = K.dot(a, K.OK, 6, true);
        sub = K.mono(a, "", 12, K.SUBTLE);
        K.one(sub);
        col.addView(header("Discord", statusLine(a, dot, sub)));

        LinearLayout top = K.col(a);
        verdict = K.text(a, "", 24, K.DIM, K.MEDIUM);
        verdict.setLetterSpacing(-0.025f);
        K.lineHeight(verdict, 30);
        top.addView(verdict);
        fixBox = K.col(a);
        top.addView(fixBox);
        pushAll = K.button(a, "Refresh everything in Discord", K.PRIMARY, R.drawable.i_refresh);
        pushAll.setOnClickListener(v -> pushAll());
        top.addView(pushAll, K.margins(K.lp(K.MATCH, K.dp(48)), 0, 18, 0, 0));
        pushAllNote = K.text(a, "Re-posts every panel that's switched on.", 12, K.SUBTLE, K.REGULAR);
        pushAllNote.setGravity(Gravity.CENTER);
        top.addView(pushAllNote, K.margins(K.lp(K.MATCH, K.WRAP), 0, 8, 0, 0));
        col.addView(top, gutter(22));

        LinearLayout pan = K.col(a);
        // the console's Discord page: your bot's setup, its panels and their looks
        pan.addView(K.section(a, "01", "Panels", "Discord page", v -> WebActivity.open(a, "/discord", "Discord")));
        TextView pn = K.text(a, "Messages your bot keeps up to date. Switch one off to pause it; Push posts it now.", 13, K.SUBTLE, K.REGULAR);
        K.lineHeight(pn, 18);
        pan.addView(pn, K.margins(K.lp(K.MATCH, K.WRAP), 0, 2, 0, 4));
        panelList = K.col(a);
        pan.addView(panelList);
        col.addView(pan, gutter(30));

        LinearLayout ann = K.col(a);
        ann.addView(K.section(a, "02", "Quick announcement", null, null));
        title = K.field(a, "Server back up", false);
        ann.addView(K.labelled(a, "Title", title), K.margins(K.lp(K.MATCH, K.WRAP), 0, 10, 0, 0));
        message = K.field(a, "Everything is running again. Enjoy.", true);
        ann.addView(K.labelled(a, "Message", message), K.margins(K.lp(K.MATCH, K.WRAP), 0, 12, 0, 0));
        LinearLayout cr = K.row(a);
        channel = K.text(a, "Pick a channel", 15, K.INK, K.REGULAR);
        android.graphics.drawable.GradientDrawable cb = K.fill(K.RAISED, 8);
        cb.setStroke(Math.max(1, K.dp(1)), K.CONTROL);
        channel.setBackground(cb);
        channel.setGravity(Gravity.CENTER_VERTICAL);
        channel.setPadding(K.dp(12), 0, K.dp(12), 0);
        android.graphics.drawable.Drawable chev = a.getDrawable(R.drawable.i_chevron_down).mutate();
        chev.setTint(K.MUTED);
        chev.setBounds(0, 0, K.dp(16), K.dp(16));
        channel.setCompoundDrawables(null, null, chev, null);
        channel.setOnClickListener(v -> pickChannel());
        K.ripple(channel, 8);
        cr.addView(channel, K.lp(0, K.dp(46), 1f));
        post = K.button(a, "Post", K.SECONDARY, 0);
        post.setTypeface(K.SEMIBOLD);
        post.setOnClickListener(v -> postAnnouncement());
        cr.addView(post, K.margins(K.lp(K.WRAP, K.dp(46)), 8, 0, 0, 0));
        LinearLayout chl = K.col(a);
        chl.addView(K.text(a, "Channel", 13, K.MUTED, K.MEDIUM));
        chl.addView(cr, K.margins(K.lp(K.MATCH, K.WRAP), 0, 6, 0, 0));
        ann.addView(chl, K.margins(K.lp(K.MATCH, K.WRAP), 0, 12, 0, 0));
        postNote = K.text(a, "", 12, K.SUBTLE, K.REGULAR);
        ann.addView(postNote, K.margins(K.lp(K.MATCH, K.WRAP), 0, 8, 0, 0));
        col.addView(ann, gutter(30));

        LinearLayout al = K.col(a);
        al.addView(K.section(a, "03", "Drive alerts", null, null));
        alertsBox = K.col(a);
        al.addView(alertsBox);
        col.addView(al, gutter(30));

        bind();
        return s;
    }

    @Override
    void onShow() {
        hub.refreshDiscord(null);
    }

    @Override
    void onRefresh() {
        a.refreshing(true);
        hub.refreshDiscord(() -> a.refreshing(false));
    }

    @Override
    public void onHub(int what) {
        if ((what & (Hub.DISCORD | Hub.HEALTH | Hub.STATE)) != 0) {
            bind();
        }
    }

    private boolean ready() {
        return hub.discord != null && hub.discord.optBoolean("ready");
    }

    private void bind() {
        JSONObject d = hub.discord;
        boolean ready = ready();
        String botName = d == null ? "" : Fmt.str(d, "user");
        JSONArray guilds = d == null ? new JSONArray() : Api.array(d, "guilds");
        String guild = guilds.length() > 0 ? guilds.optJSONObject(0).optString("name") : "";
        if (d == null) {
            sub.setText("checking your bot…");
            K.tintDot(dot, K.SUBTLE);
        } else if (ready) {
            sub.setText(botName + (guild.isEmpty() ? "" : " · in " + guild));
            K.tintDot(dot, K.OK);
            K.blink(dot);
        } else {
            sub.setText(d.optBoolean("has_token") ? "your bot is offline" : "your bot isn't set up");
            K.stopBlink(dot);
            K.tintDot(dot, K.CRIT);
        }

        // the verdict and, when offline, the way to fix it
        int on = 0;
        String latest = "";
        for (int i = 0; i < hub.panels.length(); i++) {
            JSONObject p = hub.panels.optJSONObject(i);
            if (p != null && p.optBoolean("enabled", p.optInt("enabled", 1) == 1)) {
                on++;
                String u = Fmt.str(p, "updated_at");
                if (u.compareTo(latest) > 0) {
                    latest = u;
                }
            }
        }
        fixBox.removeAllViews();
        if (d == null) {
            verdict.setText(K.verdict("Checking your bot…", "", K.INK));
        } else if (ready) {
            String rest = on == 0 ? "No panels are switched on." : (on == 1 ? "1 panel is" : on + " panels are") + " up to date"
                    + (latest.isEmpty() ? "." : "; the last one went out " + Fmt.ago(latest) + ".");
            verdict.setText(K.verdict("Your bot is online.", rest, K.INK));
        } else {
            // Marquee posts with your own Discord bot; its setup is the console's Discord page
            boolean token = d.optBoolean("has_token");
            verdict.setText(K.verdict(token ? "Your bot is offline." : "Your bot isn't set up yet.", token
                    ? "It has a token but can't reach Discord. Check the token on the Discord page."
                    : "Set up your own Discord bot on the Discord page, and Marquee posts with it.", K.CRIT));
            TextView fix = K.button(a, token ? "Open the Discord page" : "Set up your bot", K.SECONDARY, R.drawable.i_settings);
            fix.setOnClickListener(v -> WebActivity.open(a, "/discord", "Discord"));
            fixBox.addView(fix, K.margins(K.lp(K.WRAP, K.dp(44)), 0, 16, 0, 0));
        }
        pushAll.setEnabled(ready && on > 0 && !pushingAll);
        pushAll.setAlpha(pushAll.isEnabled() ? 1f : 0.45f);
        pushAllNote.setText(!ready ? "Works once your bot is online." : on == 0 ? "Switch a panel on first." : "Re-posts every panel that's switched on.");

        bindPanels(ready);
        bindAnnounce(ready);
        bindAlerts(ready);
    }

    private static int icon(String type) {
        switch (type) {
            case "now_playing":
                return R.drawable.i_play;
            case "storage":
                return R.drawable.i_drive;
            case "server_status":
                return R.drawable.i_server;
            case "announcement":
                return R.drawable.i_megaphone;
            default:
                return R.drawable.i_builder;
        }
    }

    private String channelName(String id) {
        for (int i = 0; i < hub.channels.length(); i++) {
            JSONObject c = hub.channels.optJSONObject(i);
            if (c != null && id.equals(c.optString("id"))) {
                return c.optString("name");
            }
        }
        return id.isEmpty() ? "no channel" : "a Discord channel";
    }

    private void bindPanels(final boolean ready) {
        String shape = hub.panels.toString() + ready + hub.channels.length();
        if (shape.equals(panelsShape)) {
            return;
        }
        panelsShape = shape;
        panelList.removeAllViews();
        if (hub.panels.length() == 0) {
            LinearLayout none = empty(a, R.drawable.i_message, "No panels yet",
                    "Panels are messages your bot keeps up to date, like Now playing. Make them on the Discord page.");
            TextView go = K.button(a, "Open the Discord page", K.SECONDARY, 0);
            go.setOnClickListener(v -> WebActivity.open(a, "/discord", "Discord"));
            none.addView(go, K.margins(K.lp(K.WRAP, K.dp(40)), 0, 14, 0, 0));
            panelList.addView(none);
            return;
        }
        for (int i = 0; i < hub.panels.length(); i++) {
            final JSONObject p = hub.panels.optJSONObject(i);
            if (p == null) {
                continue;
            }
            final boolean enabled = p.optBoolean("enabled", p.optInt("enabled", 1) == 1);
            LinearLayout r = K.row(a);
            r.setPadding(0, K.dp(10), 0, K.dp(10));
            r.addView(K.icon(a, icon(p.optString("type")), 20, K.MUTED));
            LinearLayout t = K.col(a);
            TextView name = K.text(a, Fmt.first(p.optString("name"), "Panel"), 15, K.INK, K.SEMIBOLD);
            K.one(name);
            t.addView(name);
            String upd = Fmt.ago(Fmt.str(p, "updated_at"));
            String state = !enabled ? "paused" : !upd.isEmpty() ? "updated " + upd
                    : p.isNull("message_id") || Fmt.str(p, "message_id").isEmpty() ? "not posted yet" : "posted";
            final TextView meta = K.text(a, channelName(p.optString("channel_id")) + " · " + state, 12, K.SUBTLE, K.REGULAR);
            K.one(meta);
            t.addView(meta, K.margins(K.lp(K.MATCH, K.WRAP), 0, 3, 0, 0));
            r.addView(t, K.margins(K.lp(0, K.WRAP, 1f), 12, 0, 8, 0));
            final TextView push = K.button(a, "Push", K.SECONDARY, 0);
            push.setTextSize(13);
            push.setMinHeight(K.dp(36));
            push.setMinimumHeight(K.dp(36));
            push.setPadding(K.dp(12), 0, K.dp(12), 0);
            push.setContentDescription("Push " + name.getText() + " now");
            push.setEnabled(ready && enabled);
            push.setAlpha(push.isEnabled() ? 1f : 0.45f);
            push.setOnClickListener(v -> {
                push.setEnabled(false);
                push.setText("…");
                hub.act(() -> Api.post(a, "/api/panels/" + p.optInt("id") + "/push", new JSONObject()), err -> {
                    push.setEnabled(true);
                    push.setText("Push");
                    if (err == null) {
                        meta.setText(channelName(p.optString("channel_id")) + " · pushed just now");
                        meta.setTextColor(K.OK);
                        Notice.show(a, "Pushed " + name.getText() + " to " + channelName(p.optString("channel_id")), K.OK, 61);
                    } else {
                        Notice.show(a, err, K.CRIT, 61);
                    }
                });
            });
            r.addView(push, K.lp(K.WRAP, K.dp(36)));
            final Toggle tg = new Toggle(a, enabled, name.getText().toString());
            tg.setOnChange(onNow -> {
                JSONObject body = new JSONObject();
                try {
                    body.put("name", p.optString("name"));
                    body.put("type", p.optString("type"));
                    body.put("channel_id", p.optString("channel_id"));
                    if (!p.isNull("template_id")) {
                        body.put("template_id", p.optInt("template_id"));
                    }
                    body.put("interval", p.optInt("interval", 30));
                    body.put("enabled", onNow);
                } catch (org.json.JSONException ignored) {
                    // can't happen
                }
                hub.act(() -> Api.put(a, "/api/panels/" + p.optInt("id"), body), err -> {
                    if (err == null) {
                        Notice.show(a, name.getText() + (onNow ? " is on" : " is paused"), onNow ? K.OK : K.SUBTLE, 61);
                        hub.refreshDiscord(null);
                    } else {
                        tg.set(!onNow, true);
                        Notice.show(a, err, K.CRIT, 61);
                    }
                });
            });
            r.addView(tg, K.margins(K.lp(K.WRAP, K.WRAP), 4, 0, 0, 0));
            panelList.addView(r);
            panelList.addView(K.hairline(a));
        }
    }

    private void pushAll() {
        if (pushingAll) {
            return;
        }
        pushingAll = true;
        pushAll.setEnabled(false);
        pushAll.setText("Refreshing…");
        final JSONArray ps = hub.panels;
        hub.act(() -> {
            java.io.IOException last = null;
            for (int i = 0; i < ps.length(); i++) {
                JSONObject p = ps.optJSONObject(i);
                if (p != null && p.optBoolean("enabled", p.optInt("enabled", 1) == 1)) {
                    try {
                        Api.post(a, "/api/panels/" + p.optInt("id") + "/push", new JSONObject());
                    } catch (java.io.IOException e) {
                        last = e;
                    }
                }
            }
            if (last != null) {
                throw last;
            }
        }, err -> {
            pushingAll = false;
            pushAll.setText("Refresh everything in Discord");
            Notice.show(a, err == null ? "Everything in Discord is up to date" : err, err == null ? K.OK : K.CRIT, 61);
            hub.refreshDiscord(null);
        });
    }

    // ---------------------------------------------------------- announce
    private void bindAnnounce(boolean ready) {
        if (channelId.isEmpty()) {
            for (int i = 0; i < hub.channels.length(); i++) {
                JSONObject c = hub.channels.optJSONObject(i);
                if (c != null && c.optString("name").contains("announce")) {
                    channelId = c.optString("id");
                    break;
                }
            }
        }
        channel.setText(channelId.isEmpty() ? "Pick a channel" : channelName(channelId));
        channel.setTextColor(channelId.isEmpty() ? K.SUBTLE : K.INK);
        post.setEnabled(ready);
        post.setAlpha(ready ? 1f : 0.45f);
        channel.setEnabled(ready);
        postNote.setText(ready ? "Posts a simple message as your bot, with the time." : "Works once your bot is online.");
    }

    private void pickChannel() {
        final JSONArray ch = hub.channels;
        if (ch.length() == 0) {
            Notice.show(a, "Your bot can't see any channels yet.", K.WARN, 61);
            return;
        }
        String[] names = new String[ch.length()];
        int sel = -1;
        for (int i = 0; i < ch.length(); i++) {
            JSONObject c = ch.optJSONObject(i);
            names[i] = c.optString("name") + (ch.length() > 1 && !c.optString("guild").isEmpty() ? "  ·  " + c.optString("guild") : "");
            if (c.optString("id").equals(channelId)) {
                sel = i;
            }
        }
        new AlertDialog.Builder(a, R.style.Theme_Marquee_Dialog)
                .setTitle("Post to")
                .setSingleChoiceItems(names, sel, (dlg, which) -> {
                    channelId = ch.optJSONObject(which).optString("id");
                    prefs.edit().putString("announce_channel", channelId).apply();
                    bindAnnounce(ready());
                    dlg.dismiss();
                })
                .setNegativeButton(android.R.string.cancel, null)
                .show();
    }

    private void postAnnouncement() {
        final String t = title.getText().toString().trim(), m = message.getText().toString().trim();
        if (t.isEmpty() && m.isEmpty()) {
            Notice.show(a, "Write a title or a message first.", K.WARN, 61);
            title.requestFocus();
            return;
        }
        if (channelId.isEmpty()) {
            pickChannel();
            return;
        }
        final String where = channelName(channelId);
        post.setEnabled(false);
        post.setText("Posting…");
        JSONObject body = new JSONObject();
        try {
            body.put("channel_id", channelId);
            body.put("spec", new JSONObject().put("title", t).put("description", m).put("color", "#3FD0FF").put("show_timestamp", true));
        } catch (org.json.JSONException ignored) {
            // can't happen
        }
        hub.act(() -> Api.post(a, "/api/announce", body), err -> {
            post.setEnabled(true);
            post.setText("Post");
            if (err == null) {
                title.setText("");
                message.setText("");
                Notice.show(a, "Posted to " + where, K.OK, 61);
            } else {
                Notice.show(a, err, K.CRIT, 61);
            }
        });
    }

    // ------------------------------------------------------------ alerts
    private void bindAlerts(boolean ready) {
        alertsBox.removeAllViews();
        JSONObject h = hub.health;
        JSONObject set = h == null ? null : h.optJSONObject("settings");
        String chId = set == null ? "" : Fmt.str(set, "health_alert_channel_id");
        LinearLayout r = K.row(a);
        r.setPadding(0, K.dp(12), 0, K.dp(12));
        LinearLayout t = K.col(a);
        if (chId.isEmpty()) {
            t.addView(K.text(a, "No alert channel yet", 15, K.INK, K.REGULAR));
            TextView n = K.text(a, "Pick one in Settings so drive problems reach Discord.", 13, K.SUBTLE, K.REGULAR);
            t.addView(n, K.margins(K.lp(K.MATCH, K.WRAP), 0, 3, 0, 0));
            r.addView(t, K.lp(0, K.WRAP, 1f));
            TextView open = K.button(a, "Settings", K.SECONDARY, 0);
            open.setTextSize(13);
            open.setOnClickListener(v -> WebActivity.open(a, "/settings", "Settings"));
            r.addView(open, K.margins(K.lp(K.WRAP, K.dp(40)), 8, 0, 0, 0));
        } else {
            t.addView(K.text(a, "Alerts go to " + channelName(chId), 15, K.INK, K.REGULAR));
            TextView n = K.text(a, "Check they still arrive.", 13, K.SUBTLE, K.REGULAR);
            t.addView(n, K.margins(K.lp(K.MATCH, K.WRAP), 0, 3, 0, 0));
            r.addView(t, K.lp(0, K.WRAP, 1f));
            final TextView test = K.button(a, "Send test", K.SECONDARY, 0);
            test.setTextSize(13);
            test.setEnabled(ready);
            test.setAlpha(ready ? 1f : 0.45f);
            final String where = channelName(chId);
            test.setOnClickListener(v -> {
                test.setEnabled(false);
                hub.act(() -> Api.post(a, "/api/storage/health/test", new JSONObject()), err -> {
                    test.setEnabled(true);
                    Notice.show(a, err == null ? "Test alert sent to " + where : err, err == null ? K.OK : K.CRIT, 61);
                });
            });
            r.addView(test, K.margins(K.lp(K.WRAP, K.dp(40)), 8, 0, 0, 0));
        }
        alertsBox.addView(r);
    }
}
