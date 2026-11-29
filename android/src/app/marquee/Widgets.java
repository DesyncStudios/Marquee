package app.marquee;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.util.SizeF;
import android.widget.RemoteViews;

import org.json.JSONObject;

import java.io.IOException;
import java.util.HashMap;
import java.util.Map;

/**
 * What the widgets share: one fetch per refresh, layouts for every size (the
 * launcher picks as you resize; older Android gets the one that fits), the
 * tap targets, and the plain-words problem states.
 */
public final class Widgets {
    public static final String ACTION_REFRESH = "app.marquee.WIDGET_REFRESH";
    static final int FLAGS = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;

    /** A layout and the smallest size (dp) it's meant for. */
    static final class Size {
        final float w, h;
        final int layout;

        Size(float w, float h, int layout) {
            this.w = w;
            this.h = h;
            this.layout = layout;
        }
    }

    interface Builder {
        RemoteViews build(int layout);
    }

    /**
     * Text drawn as a picture in the app's own type (Instrument Serif titles,
     * Geist Mono numbers): launchers inflate widgets in a restricted context
     * that ignores app fonts. The caller sets the words as the content description.
     */
    static android.graphics.Bitmap text(Context c, CharSequence s, android.graphics.Typeface tf, float sp, int color, float maxWidthDp) {
        android.util.DisplayMetrics m = c.getResources().getDisplayMetrics();
        android.text.TextPaint p = new android.text.TextPaint(android.graphics.Paint.ANTI_ALIAS_FLAG);
        p.setTypeface(tf);
        p.setTextSize(sp * m.scaledDensity);
        p.setColor(color);
        CharSequence t = android.text.TextUtils.ellipsize(s == null ? "" : s, p, maxWidthDp * m.density, android.text.TextUtils.TruncateAt.END);
        android.graphics.Paint.FontMetricsInt fm = p.getFontMetricsInt();
        int w = Math.max(1, (int) Math.ceil(p.measureText(t, 0, t.length())) + 2);
        int h = Math.max(1, fm.descent - fm.ascent);
        android.graphics.Bitmap b = android.graphics.Bitmap.createBitmap(w, h, android.graphics.Bitmap.Config.ARGB_8888);
        b.setDensity(m.densityDpi);
        new android.graphics.Canvas(b).drawText(t, 0, t.length(), 1, -fm.ascent, p);
        return b;
    }

    private Widgets() {
    }

    public static void refreshAll(Context c) {
        for (Class<?> k : new Class<?>[]{StatsWidget.class, NowPlayingWidget.class, RecentlyAddedWidget.class, QuickControlsWidget.class}) {
            c.sendBroadcast(new Intent(c, k).setAction(ACTION_REFRESH));
        }
    }

    static PendingIntent openApp(Context c, String path, int requestCode) {
        Intent i = new Intent(c, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP)
                .setAction("app.marquee.OPEN." + requestCode);
        if (path != null) {
            i.putExtra(MainActivity.EXTRA_PATH, path);
        }
        return PendingIntent.getActivity(c, requestCode, i, FLAGS);
    }

    static PendingIntent openTab(Context c, int tab, int requestCode) {
        Intent i = new Intent(c, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP)
                .setAction("app.marquee.TAB." + tab).putExtra(MainActivity.EXTRA_TAB, tab);
        return PendingIntent.getActivity(c, requestCode, i, FLAGS);
    }

    /** Every size's views (Android 12+), else the biggest layout that fits this widget. */
    static RemoteViews responsive(AppWidgetManager m, int id, Size[] sizes, Builder b) {
        if (Build.VERSION.SDK_INT >= 31) {
            Map<SizeF, RemoteViews> map = new HashMap<>();
            for (Size s : sizes) {
                map.put(new SizeF(s.w, s.h), b.build(s.layout));
            }
            return new RemoteViews(map);
        }
        Bundle o = m.getAppWidgetOptions(id);
        int w = o.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH, 0);
        int h = o.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT, 0);
        Size best = null, smallest = sizes[0];
        for (Size s : sizes) {
            if (s.w * s.h < smallest.w * smallest.h) {
                smallest = s;
            }
            if (s.w <= w && s.h <= h && (best == null || s.w * s.h > best.w * best.h)) {
                best = s;
            }
        }
        return b.build((best == null ? smallest : best).layout);
    }

    /** A widget that shows Marquee's dashboard. Subclasses fill in their views per layout. */
    public abstract static class Live extends AppWidgetProvider {
        protected abstract Size[] sizes();

        /** Anything else to fetch (in the background) besides /api/dashboard. */
        protected JSONObject extra(Context app) throws IOException {
            return null;
        }

        /** data is null when there's a problem; problem then says what, in plain words. */
        protected abstract void bind(Context c, RemoteViews v, int layout, JSONObject data, JSONObject extra, String problem);

        protected void after(Context c, JSONObject data) {
        }

        @Override
        public void onReceive(Context c, Intent intent) {
            if (ACTION_REFRESH.equals(intent.getAction())) {
                refresh(c);
            } else {
                super.onReceive(c, intent);
            }
        }

        @Override
        public void onUpdate(Context c, AppWidgetManager m, int[] ids) {
            refresh(c);
        }

        @Override
        public void onAppWidgetOptionsChanged(Context c, AppWidgetManager m, int id, Bundle options) {
            if (Build.VERSION.SDK_INT < 31) {
                refresh(c); // older Android: pick the layout for the new size
            }
        }

        private void refresh(Context c) {
            final BroadcastReceiver.PendingResult pending = goAsync();
            final Context app = c.getApplicationContext();
            new Thread(() -> {
                try {
                    K.init(app);
                    JSONObject data = null, more = null;
                    String problem = null;
                    if (!Prefs.configured(app)) {
                        problem = app.getString(R.string.w_setup);
                    } else {
                        try {
                            data = Api.get(app, "/api/dashboard?days=30");
                            try {
                                more = extra(app);
                            } catch (IOException ignored) {
                                // the extra is a nicety
                            }
                        } catch (Api.ApiException e) {
                            problem = e.code == 401 ? app.getString(R.string.w_signin) : app.getString(R.string.w_error, e.code);
                        } catch (Exception e) {
                            problem = app.getString(R.string.w_offline);
                        }
                    }
                    push(app, data, more, problem);
                    after(app, data);
                } finally {
                    pending.finish();
                }
            }, "marquee-widget").start();
        }

        private void push(final Context c, final JSONObject data, final JSONObject more, final String problem) {
            AppWidgetManager m = AppWidgetManager.getInstance(c);
            int[] ids = m.getAppWidgetIds(new ComponentName(c, getClass()));
            for (int id : ids) {
                RemoteViews v = responsive(m, id, sizes(), layout -> {
                    RemoteViews r = new RemoteViews(c.getPackageName(), layout);
                    r.setOnClickPendingIntent(android.R.id.background, openApp(c, null, 0));
                    bind(c, r, layout, data, more, problem);
                    return r;
                });
                m.updateAppWidget(id, v);
            }
        }
    }
}
