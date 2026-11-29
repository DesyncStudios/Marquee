package app.marquee;

import android.content.Context;
import android.widget.ImageView;

/** A 2:3 poster with soft corners on the art fallback colour. Presses down to 97 %. */
final class Poster extends ImageView {
    private final boolean fixed;

    /** Width follows the layout; height is 1.5 × width. */
    Poster(Context c, float radiusDp) {
        super(c);
        this.fixed = false;
        setup(radiusDp);
    }

    /** A fixed size in dp. */
    Poster(Context c, float wDp, float hDp, float radiusDp) {
        super(c);
        this.fixed = true;
        setup(radiusDp);
        setLayoutParams(new android.widget.LinearLayout.LayoutParams(K.dp(wDp), K.dp(hDp)));
    }

    private void setup(float radiusDp) {
        setScaleType(ScaleType.CENTER_CROP);
        setBackgroundColor(K.TINT);
        K.round(this, radiusDp);
    }

    void load(String url) {
        Images.load(this, url, Images.POSTER);
    }

    @Override
    protected void onMeasure(int w, int h) {
        if (fixed) {
            super.onMeasure(w, h);
            return;
        }
        int width = MeasureSpec.getSize(w);
        super.onMeasure(MeasureSpec.makeMeasureSpec(width, MeasureSpec.EXACTLY),
                MeasureSpec.makeMeasureSpec(Math.round(width * 1.5f), MeasureSpec.EXACTLY));
    }
}
