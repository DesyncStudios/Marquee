package app.marquee;

import android.animation.ObjectAnimator;
import android.animation.StateListAnimator;
import android.animation.ValueAnimator;
import android.content.Context;
import android.content.res.ColorStateList;
import android.content.res.Resources;
import android.graphics.Color;
import android.graphics.Outline;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.TextPaint;
import android.text.TextUtils;
import android.text.style.ForegroundColorSpan;
import android.text.style.MetricAffectingSpan;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewOutlineProvider;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * The kit: Marquee's colours, type and the small building blocks every screen
 * is made of (text styles, section heads, hairlines, buttons, the live dot).
 * Screens are built in code from these, so they all look like one app.
 */
final class K {
    // Graphite (the Mix). The interface never takes colour from artwork.
    static final int GROUND = 0xFF0B0C0F, SURFACE = 0xFF121419, RAISED = 0xFF181B21, ACTIVE = 0xFF20242C,
            LINE = 0xFF23262E, CONTROL = 0xFF666D7D, INK = 0xFFECEEF2, MUTED = 0xFFA3A8B4, SUBTLE = 0xFF868C99,
            DIM = 0xFF7D8391, SIGNAL = 0xFF3FD0FF, OK = 0xFF3BE0A1, WARN = 0xFFFFB23F, CRIT = 0xFFFF6B7A,
            INFO = 0xFF7DB4FF, TINT = 0xFF1A1F27, TILE = 0xFF15181E, BAR = 0xFF2E323B, BAR_RECENT = 0xFF5A606C,
            ON_ART = 0xFFC9CDD6, FAINT = 0xFF5A606C;

    static Typeface REGULAR, MEDIUM, SEMIBOLD, MONO, SERIF;
    private static float density = 3f;

    private K() {
    }

    static void init(Context c) {
        density = c.getResources().getDisplayMetrics().density;
        if (SERIF != null) {
            return;
        }
        Resources r = c.getResources();
        REGULAR = r.getFont(R.font.geist_regular);
        MEDIUM = r.getFont(R.font.geist_medium);
        SEMIBOLD = r.getFont(R.font.geist_semibold);
        MONO = r.getFont(R.font.geist_mono_medium);
        SERIF = r.getFont(R.font.instrument_serif);
    }

    static int dp(float v) {
        return Math.round(v * density);
    }

    /** Is the system letting apps animate? (Off with "Remove animations".) */
    static boolean motion() {
        return ValueAnimator.areAnimatorsEnabled();
    }

    // ------------------------------------------------------------------ text
    static TextView text(Context c, CharSequence s, float sp, int color, Typeface tf) {
        TextView t = new TextView(c);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setTypeface(tf);
        t.setIncludeFontPadding(false);
        return t;
    }

    /** Sets the line height in sp (TextView.setLineHeight is Android 9+). */
    static TextView lineHeight(TextView t, float sp) {
        int px = Math.round(sp * t.getResources().getDisplayMetrics().scaledDensity);
        int font = t.getPaint().getFontMetricsInt(null);
        t.setLineSpacing(Math.max(0, px - font), 1f);
        return t;
    }

    static TextView one(TextView t) {
        t.setMaxLines(1);
        t.setEllipsize(TextUtils.TruncateAt.END);
        return t;
    }

    static TextView mono(Context c, CharSequence s, float sp, int color) {
        return text(c, s, sp, color, MONO);
    }

    static TextView pageTitle(Context c, String s) {
        TextView t = text(c, s, 28, INK, SEMIBOLD);
        t.setLetterSpacing(-0.03f);
        return t;
    }

    static TextView eyebrow(Context c, String s, int color) {
        TextView t = text(c, s, 11, color, MEDIUM);
        t.setLetterSpacing(0.16f);
        return t;
    }

    /** "Home Media is healthy." in ink, the rest dimmer: the verdict voice. */
    static CharSequence verdict(String lead, String rest, int leadColor) {
        SpannableStringBuilder b = new SpannableStringBuilder(lead);
        b.setSpan(new ForegroundColorSpan(leadColor), 0, lead.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        if (rest != null && !rest.isEmpty()) {
            b.append(' ').append(rest);
        }
        return b;
    }

    /** A typeface for part of a text (TypefaceSpan(Typeface) is Android 9+). */
    static final class Face extends MetricAffectingSpan {
        private final Typeface tf;

        Face(Typeface tf) {
            this.tf = tf;
        }

        @Override
        public void updateDrawState(TextPaint p) {
            p.setTypeface(tf);
        }

        @Override
        public void updateMeasureState(TextPaint p) {
            p.setTypeface(tf);
        }
    }

    /** Appends s in the given colour (and typeface, if any). */
    static SpannableStringBuilder add(SpannableStringBuilder b, String s, int color, Typeface tf) {
        int start = b.length();
        b.append(s);
        b.setSpan(new ForegroundColorSpan(color), start, b.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        if (tf != null) {
            b.setSpan(new Face(tf), start, b.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        return b;
    }

    // --------------------------------------------------------------- layout
    static LinearLayout col(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    static LinearLayout row(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.HORIZONTAL);
        l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }

    static LinearLayout.LayoutParams lp(int w, int h) {
        return new LinearLayout.LayoutParams(w, h);
    }

    static LinearLayout.LayoutParams lp(int w, int h, float weight) {
        return new LinearLayout.LayoutParams(w, h, weight);
    }

    static LinearLayout.LayoutParams margins(LinearLayout.LayoutParams p, int l, int t, int r, int b) {
        p.setMargins(dp(l), dp(t), dp(r), dp(b));
        return p;
    }

    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;

    static View hairline(Context c) {
        View v = new View(c);
        v.setBackgroundColor(LINE);
        v.setLayoutParams(lp(MATCH, Math.max(1, dp(1))));
        return v;
    }

    static View space(Context c, int h) {
        View v = new View(c);
        v.setLayoutParams(lp(1, dp(h)));
        return v;
    }

    static View grow(Context c) {
        View v = new View(c);
        v.setLayoutParams(lp(0, 1, 1f));
        return v;
    }

    static GradientDrawable fill(int color, float radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(radiusDp));
        return g;
    }

    static GradientDrawable outline(int stroke, float radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(Color.TRANSPARENT);
        g.setStroke(Math.max(1, dp(1)), stroke);
        g.setCornerRadius(dp(radiusDp));
        return g;
    }

    /** Rounds a view's corners (clips artwork to them). */
    static void round(View v, float radiusDp) {
        final int r = dp(radiusDp);
        v.setOutlineProvider(new ViewOutlineProvider() {
            @Override
            public void getOutline(View view, Outline o) {
                o.setRoundRect(0, 0, view.getWidth(), view.getHeight(), r);
            }
        });
        v.setClipToOutline(true);
    }

    // --------------------------------------------------------------- touch
    /** A row's press: its ground steps up (a ripple in the row's own shape). */
    static void ripple(View v) {
        v.setForeground(new RippleDrawable(ColorStateList.valueOf(0x1FECEEF2), null, new ColorDrawable(Color.WHITE)));
        v.setClickable(true);
        v.setFocusable(true);
    }

    static void ripple(View v, float radiusDp) {
        v.setForeground(new RippleDrawable(ColorStateList.valueOf(0x1FECEEF2), null, fill(Color.WHITE, radiusDp)));
        v.setClickable(true);
        v.setFocusable(true);
    }

    /** Media press: shrinks to 97 % while held. */
    static void pressScale(View v) {
        StateListAnimator s = new StateListAnimator();
        s.addState(new int[]{android.R.attr.state_pressed}, set(v, 0.97f, 110));
        s.addState(new int[0], set(v, 1f, 180));
        v.setStateListAnimator(s);
        v.setClickable(true);
        v.setFocusable(true);
    }

    private static android.animation.Animator set(View v, float scale, long ms) {
        android.animation.AnimatorSet a = new android.animation.AnimatorSet();
        a.playTogether(ObjectAnimator.ofFloat(v, "scaleX", scale), ObjectAnimator.ofFloat(v, "scaleY", scale));
        a.setDuration(ms);
        return a;
    }

    // ------------------------------------------------------------- pieces
    static ImageView icon(Context c, int res, int sizeDp, int color) {
        ImageView i = new ImageView(c);
        i.setImageResource(res);
        i.setImageTintList(ColorStateList.valueOf(color));
        i.setLayoutParams(lp(dp(sizeDp), dp(sizeDp)));
        i.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        return i;
    }

    /** A round 44 dp icon button (top bars). */
    static ImageView iconButton(Context c, int res, String label, View.OnClickListener l) {
        ImageView i = new ImageView(c);
        i.setImageResource(res);
        i.setImageTintList(ColorStateList.valueOf(INK));
        i.setScaleType(ImageView.ScaleType.CENTER);
        i.setContentDescription(label);
        i.setLayoutParams(lp(dp(44), dp(44)));
        i.setOnClickListener(l);
        ripple(i, 22);
        return i;
    }

    /** The status dot; blinks slowly when live. */
    static View dot(Context c, int color, int sizeDp, boolean blink) {
        View v = new View(c);
        GradientDrawable g = new GradientDrawable();
        g.setShape(GradientDrawable.OVAL);
        g.setColor(color);
        v.setBackground(g);
        v.setLayoutParams(lp(dp(sizeDp), dp(sizeDp)));
        if (blink) {
            blink(v);
        }
        return v;
    }

    static void tintDot(View v, int color) {
        if (v.getBackground() instanceof GradientDrawable) {
            ((GradientDrawable) v.getBackground()).setColor(color);
        }
    }

    static void blink(final View v) {
        if (!motion() || v.getTag(R.id.blink) != null) {
            return;
        }
        final ObjectAnimator a = ObjectAnimator.ofFloat(v, "alpha", 1f, 0.3f);
        a.setDuration(1200);
        a.setRepeatCount(ValueAnimator.INFINITE);
        a.setRepeatMode(ValueAnimator.REVERSE);
        v.setTag(R.id.blink, a);
        v.addOnAttachStateChangeListener(new View.OnAttachStateChangeListener() {
            @Override
            public void onViewAttachedToWindow(View view) {
                if (!a.isStarted()) {
                    a.start();
                }
            }

            @Override
            public void onViewDetachedFromWindow(View view) {
                a.cancel();
                view.setAlpha(1f);
            }
        });
        if (v.isAttachedToWindow()) {
            a.start();
        }
    }

    static void stopBlink(View v) {
        Object a = v.getTag(R.id.blink);
        if (a instanceof ObjectAnimator) {
            ((ObjectAnimator) a).cancel();
            v.setTag(R.id.blink, null);
        }
        v.setAlpha(1f);
    }

    /** "01  Server pulse  ──────  Server" */
    static LinearLayout section(Context c, String index, String title, String action, View.OnClickListener onAction) {
        LinearLayout r = row(c);
        r.setGravity(Gravity.CENTER_VERTICAL);
        TextView n = mono(c, index, 11, SUBTLE);
        r.addView(n, lp(WRAP, WRAP));
        TextView t = text(c, title, 15, INK, SEMIBOLD);
        t.setAccessibilityHeading(true);
        r.addView(t, margins(lp(WRAP, WRAP), 10, 0, 10, 0));
        View rule = new View(c);
        rule.setBackgroundColor(LINE);
        r.addView(rule, lp(0, Math.max(1, dp(1)), 1f));
        if (action != null) {
            TextView a = text(c, action, 13, MUTED, REGULAR);
            a.setPadding(dp(10), dp(12), dp(4), dp(12));
            if (onAction != null) {
                a.setOnClickListener(onAction);
                ripple(a, 8);
            }
            r.addView(a, lp(WRAP, WRAP));
        }
        r.setMinimumHeight(dp(44));
        return r;
    }

    /** Buttons: PRIMARY (inverted ink fill), SECONDARY (outline), DANGER (crit outline), QUIET (text only). */
    static final int PRIMARY = 0, SECONDARY = 1, DANGER = 2, QUIET = 3;

    static TextView button(Context c, String label, int kind, int iconRes) {
        TextView b = text(c, label, kind == PRIMARY ? 15 : 14, kind == PRIMARY ? GROUND : kind == DANGER ? CRIT : INK,
                kind == PRIMARY ? SEMIBOLD : MEDIUM);
        b.setGravity(Gravity.CENTER);
        b.setPadding(dp(kind == QUIET ? 12 : 16), 0, dp(kind == QUIET ? 12 : 16), 0);
        b.setMinHeight(dp(44));
        b.setMinimumHeight(dp(44));
        if (kind == PRIMARY) {
            b.setBackground(fill(INK, 8));
        } else if (kind == SECONDARY) {
            b.setBackground(outline(CONTROL, 8));
        } else if (kind == DANGER) {
            b.setBackground(outline(0x99FF6B7A, 8));
        }
        if (iconRes != 0) {
            Drawable d = c.getDrawable(iconRes).mutate();
            d.setTint(kind == PRIMARY ? GROUND : kind == DANGER ? CRIT : INK);
            d.setBounds(0, 0, dp(18), dp(18));
            b.setCompoundDrawables(d, null, null, null);
            b.setCompoundDrawablePadding(dp(8));
        }
        ripple(b, 8);
        return b;
    }

    /** A small two-line block: label over value (spec sheets). */
    static LinearLayout spec(Context c, String label, CharSequence value, boolean mono, int color) {
        LinearLayout l = col(c);
        l.addView(text(c, label, 12, SUBTLE, REGULAR));
        TextView v = mono ? mono(c, value, 13, color) : text(c, value, 14, color, REGULAR);
        one(v);
        l.addView(v, margins(lp(MATCH, WRAP), 0, 4, 0, 0));
        return l;
    }

    // ------------------------------------------------------------- motion
    /** First load: a section rises 8 dp and fades in, 40 ms after the one before. */
    static void rise(View v, int order) {
        if (!motion()) {
            return;
        }
        v.setAlpha(0f);
        v.setTranslationY(dp(8));
        v.animate().alpha(1f).translationY(0f).setStartDelay(order * 40L).setDuration(420)
                .setInterpolator(new android.view.animation.DecelerateInterpolator(2f)).start();
    }

    /** Numbers count up once; afterwards they just change. */
    static void countUp(final TextView t, final long to, final java.text.NumberFormat f, final CharSequence suffix) {
        if (!motion() || to <= 0) {
            t.setText(suffix == null ? f.format(to) : new SpannableStringBuilder(f.format(to)).append(suffix));
            return;
        }
        ValueAnimator a = ValueAnimator.ofFloat(0f, 1f);
        a.setDuration(700);
        a.setInterpolator(new android.view.animation.DecelerateInterpolator(1.6f));
        a.addUpdateListener(an -> {
            long n = Math.round(to * (float) an.getAnimatedValue());
            t.setText(suffix == null ? f.format(n) : new SpannableStringBuilder(f.format(n)).append(suffix));
        });
        a.start();
    }

    /** A text field: raised ground, a control-coloured outline, ink text. */
    static android.widget.EditText field(Context c, String hint, boolean multiline) {
        android.widget.EditText e = new android.widget.EditText(c);
        e.setHint(hint);
        e.setHintTextColor(SUBTLE);
        e.setTextColor(INK);
        e.setTextSize(15);
        e.setTypeface(REGULAR);
        GradientDrawable g = fill(RAISED, 8);
        g.setStroke(Math.max(1, dp(1)), CONTROL);
        e.setBackground(g);
        e.setPadding(dp(12), dp(multiline ? 10 : 0), dp(12), dp(multiline ? 10 : 0));
        if (multiline) {
            e.setMinLines(3);
            e.setGravity(Gravity.TOP | Gravity.START);
            e.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE
                    | android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        } else {
            e.setSingleLine(true);
            e.setMinHeight(dp(46));
            e.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        }
        return e;
    }

    /** A label over a field. */
    static LinearLayout labelled(Context c, String label, View field) {
        LinearLayout l = col(c);
        l.addView(text(c, label, 13, MUTED, MEDIUM));
        l.addView(field, margins(lp(MATCH, WRAP), 0, 6, 0, 0));
        return l;
    }

    static FrameLayout.LayoutParams frame(int w, int h, int gravity) {
        return new FrameLayout.LayoutParams(w, h, gravity);
    }
}
