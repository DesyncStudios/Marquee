package app.marquee;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;

import java.util.ArrayList;
import java.util.List;

/**
 * The array as its drive bays: each bay fills with its temperature (20–60 °C)
 * in its status colour, with its name and temperature underneath.
 */
final class DriveBays extends View {
    static final class Bay {
        final String name, temp;
        final float level;
        final int color;

        Bay(String name, String temp, float level, int color) {
            this.name = name;
            this.temp = temp;
            this.level = level;
            this.color = color;
        }
    }

    private List<Bay> bays = new ArrayList<>();
    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG), t = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF r = new RectF();
    private final float bayH = K.dp(112), label = K.dp(26);

    DriveBays(Context c) {
        super(c);
        t.setTypeface(K.MONO);
        t.setTextSize(K.dp(12));
    }

    void set(List<Bay> list) {
        bays = list;
        StringBuilder d = new StringBuilder();
        for (Bay b : list) {
            d.append(b.name).append(' ').append(b.temp).append(". ");
        }
        setContentDescription(d.toString());
        requestLayout();
        invalidate();
    }

    @Override
    protected void onMeasure(int w, int h) {
        int rows = Math.max(1, (int) Math.ceil(bays.size() / 4.0));
        setMeasuredDimension(MeasureSpec.getSize(w), Math.round(rows * (bayH + label) + (rows - 1) * K.dp(14)));
    }

    @Override
    protected void onDraw(Canvas c) {
        int cols = Math.min(4, Math.max(1, bays.size()));
        float gap = K.dp(10);
        float w = (getWidth() - gap * (cols - 1)) / cols;
        float rad = K.dp(6);
        for (int i = 0; i < bays.size(); i++) {
            Bay b = bays.get(i);
            int col = i % 4, row = i / 4;
            float x = col * (w + gap), y = row * (bayH + label + K.dp(14));
            p.setColor(K.SURFACE);
            r.set(x, y, x + w, y + bayH);
            c.drawRoundRect(r, rad, rad, p);
            // the fill, clipped to the bay
            c.save();
            c.clipRect(x, y, x + w, y + bayH);
            float fy = y + bayH * (1 - Math.max(0.04f, Math.min(1f, b.level)));
            p.setColor((b.color & 0x00FFFFFF) | 0x29000000);
            r.set(x, fy, x + w, y + bayH);
            c.drawRoundRect(r, rad, rad, p);
            p.setColor(b.color);
            c.drawRect(x, fy, x + w, fy + K.dp(2), p);
            c.restore();
            // grille and the activity light
            p.setColor(K.BAR);
            for (int g = 0; g < 3; g++) {
                c.drawRect(x + K.dp(10), y + K.dp(10) + g * K.dp(5), x + K.dp(24), y + K.dp(12) + g * K.dp(5), p);
            }
            p.setColor(b.color);
            c.drawCircle(x + w - K.dp(11), y + K.dp(11), K.dp(2.5f), p);
            // labels
            float ty = y + bayH + K.dp(18);
            t.setColor(K.INK);
            t.setTextAlign(Paint.Align.LEFT);
            c.drawText(b.name, x, ty, t);
            t.setColor(K.MUTED);
            t.setTextAlign(Paint.Align.RIGHT);
            c.drawText(b.temp, x + w, ty, t);
        }
    }
}
