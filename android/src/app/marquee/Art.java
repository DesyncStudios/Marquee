package app.marquee;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Shader;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.ImageView;

/**
 * Artwork, edge to edge, darkened to graphite where text sits on it. The
 * artwork brings its own colour; the interface never takes it.
 */
final class Art extends FrameLayout {
    final ImageView image;
    private final Scrim scrim;

    Art(Context c, int[] colors, float[] stops) {
        super(c);
        setBackgroundColor(K.TINT);
        image = new ImageView(c);
        image.setScaleType(ImageView.ScaleType.CENTER_CROP);
        image.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        addView(image, new LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT));
        scrim = new Scrim(c, colors, stops);
        addView(scrim, new LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT));
    }

    /** Bottom fade to ground (heroes). */
    static Art hero(Context c) {
        return new Art(c, new int[]{0xFF0B0C0F, 0x000B0C0F, 0x000B0C0F, 0xDB0B0C0F, 0xFF0B0C0F},
                new float[]{0f, 0.22f, 0.42f, 0.8f, 1f});
    }

    /** Stream bands and item pages: light at the top, ground at the bottom. */
    static Art band(Context c) {
        return new Art(c, new int[]{0x140B0C0F, 0x800B0C0F, 0xFF0B0C0F}, new float[]{0f, 0.5f, 1f});
    }

    static Art page(Context c) {
        return new Art(c, new int[]{0x8C0B0C0F, 0x000B0C0F, 0x1A0B0C0F, 0xE60B0C0F, 0xFF0B0C0F},
                new float[]{0f, 0.26f, 0.46f, 0.82f, 1f});
    }

    void load(String url) {
        Images.load(image, url, Images.BACKDROP);
    }

    void dim(float alpha) {
        image.setImageAlpha(Math.round(alpha * 255));
    }

    static final class Scrim extends View {
        private final int[] colors;
        private final float[] stops;
        private final Paint p = new Paint();

        Scrim(Context c, int[] colors, float[] stops) {
            super(c);
            this.colors = colors;
            this.stops = stops;
        }

        @Override
        protected void onSizeChanged(int w, int h, int ow, int oh) {
            p.setShader(new LinearGradient(0, 0, 0, h, colors, stops, Shader.TileMode.CLAMP));
        }

        @Override
        protected void onDraw(Canvas c) {
            c.drawRect(0, 0, getWidth(), getHeight(), p);
        }
    }
}
