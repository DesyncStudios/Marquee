package app.marquee;

import android.content.Context;
import android.graphics.Bitmap;
import android.view.View;
import android.widget.RemoteViews;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * The newest posters, by size: 3 (narrow), 5 in a strip (4×1), 5 with their
 * titles (4×2), or two rows of 5 (taller). Tapping one opens its page.
 */
public class RecentlyAddedWidget extends Widgets.Live {
    private static final int[] SLOTS = {R.id.w_p0, R.id.w_p1, R.id.w_p2, R.id.w_p3, R.id.w_p4,
            R.id.w_p5, R.id.w_p6, R.id.w_p7, R.id.w_p8, R.id.w_p9};
    private static final int[] CELLS = {R.id.w_c0, R.id.w_c1, R.id.w_c2, R.id.w_c3, R.id.w_c4};
    private static final int[] TITLES = {R.id.w_t0, R.id.w_t1, R.id.w_t2, R.id.w_t3, R.id.w_t4};
    private static final Widgets.Size[] SIZES = {
            new Widgets.Size(110, 90, R.layout.widget_recent_s),
            new Widgets.Size(220, 90, R.layout.widget_recent),
            new Widgets.Size(220, 170, R.layout.widget_recent_t),
            new Widgets.Size(220, 300, R.layout.widget_recent_l),
    };

    @Override
    protected Widgets.Size[] sizes() {
        return SIZES;
    }

    @Override
    protected void bind(Context c, RemoteViews v, int layout, JSONObject data, JSONObject extra, String problem) {
        boolean titled = layout == R.layout.widget_recent_t;
        int count = layout == R.layout.widget_recent_s ? 3 : layout == R.layout.widget_recent_l ? 10 : 5;
        v.setTextViewText(R.id.w_server, Hub.get(c).serverName());
        v.setOnClickPendingIntent(android.R.id.background, Widgets.openApp(c, null, 30));
        if (problem != null) {
            v.setViewVisibility(R.id.w_status, View.VISIBLE);
            v.setTextViewText(R.id.w_status, problem);
            v.setViewVisibility(R.id.w_row1, View.GONE);
            if (layout == R.layout.widget_recent_l) {
                v.setViewVisibility(R.id.w_row2, View.GONE);
            }
            return;
        }
        v.setViewVisibility(R.id.w_status, View.GONE);
        JSONArray items = Api.array(data, "recently_added");
        for (int i = 0; i < count; i++) {
            JSONObject it = i < items.length() ? items.optJSONObject(i) : null;
            int target = titled ? CELLS[i] : SLOTS[i];
            if (it == null) {
                v.setViewVisibility(target, View.INVISIBLE); // fewer new titles than slots: leave the space
                continue;
            }
            v.setViewVisibility(target, View.VISIBLE);
            String id = it.optString("id", "");
            if (!id.isEmpty()) {
                v.setOnClickPendingIntent(target, Widgets.openApp(c, "/item/" + id, 31 + i));
            }
            v.setContentDescription(target, it.optString("name", "") + ", " + Fmt.kind(it.optString("type")) + ", added " + Fmt.added(it.optString("added")));
            if (titled) {
                v.setTextViewText(TITLES[i], it.optString("name", ""));
            }
            Bitmap b = Api.poster(c, it.optString("poster", ""), 160);
            if (b != null) {
                v.setImageViewBitmap(SLOTS[i], b);
            } else {
                v.setImageViewResource(SLOTS[i], R.drawable.poster_placeholder);
            }
        }
    }
}
