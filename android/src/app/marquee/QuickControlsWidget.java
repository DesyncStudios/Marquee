package app.marquee;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.widget.RemoteViews;

/** Scan libraries, back up, restart Jellyfin (asks first), refresh the widgets: icons, labels, or a 2×2 grid. */
public class QuickControlsWidget extends AppWidgetProvider {
    private static final Widgets.Size[] SIZES = {
            new Widgets.Size(150, 40, R.layout.widget_controls_s),
            new Widgets.Size(230, 40, R.layout.widget_controls),
            new Widgets.Size(110, 180, R.layout.widget_controls_l),
    };

    @Override
    public void onReceive(Context c, Intent intent) {
        if (Widgets.ACTION_REFRESH.equals(intent.getAction())) {
            AppWidgetManager m = AppWidgetManager.getInstance(c);
            onUpdate(c, m, m.getAppWidgetIds(new ComponentName(c, getClass())));
        } else {
            super.onReceive(c, intent);
        }
    }

    @Override
    public void onUpdate(Context c, AppWidgetManager m, int[] ids) {
        for (int id : ids) {
            m.updateAppWidget(id, Widgets.responsive(m, id, SIZES, layout -> {
                RemoteViews v = new RemoteViews(c.getPackageName(), layout);
                v.setOnClickPendingIntent(R.id.b_scan, action(c, "scan", 10));
                v.setOnClickPendingIntent(R.id.b_backup, action(c, "backup", 11));
                v.setOnClickPendingIntent(R.id.b_restart, action(c, "restart", 12));
                v.setOnClickPendingIntent(R.id.b_refresh, action(c, "refresh", 13));
                return v;
            }));
        }
    }

    @Override
    public void onAppWidgetOptionsChanged(Context c, AppWidgetManager m, int id, Bundle options) {
        onUpdate(c, m, new int[]{id});
    }

    private static PendingIntent action(Context c, String what, int code) {
        Intent i = new Intent(c, ActionActivity.class)
                .setAction("app.marquee.ACTION." + what)
                .putExtra(ActionActivity.EXTRA_ACTION, what)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_NO_HISTORY);
        return PendingIntent.getActivity(c, code, i, Widgets.FLAGS);
    }
}
