package app.marquee;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Handler;
import android.os.Looper;
import android.util.LruCache;
import android.widget.ImageView;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Comparator;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Posters and backdrops: memory, then disk, then Marquee. Views get the
 * picture with a short fade the first time; after that it's instant, which
 * also makes the poster-to-page transition seamless.
 */
final class Images {
    /** One width for every poster, so a poster seen in a list is already cached for its page. */
    static final int POSTER = 360;
    static final int BACKDROP = 1280;

    private static final LruCache<String, Bitmap> MEM = new LruCache<String, Bitmap>((int) Math.min(64L << 20, Runtime.getRuntime().maxMemory() / 6)) {
        @Override
        protected int sizeOf(String key, Bitmap b) {
            return b.getByteCount();
        }
    };
    private static final ExecutorService POOL = Executors.newFixedThreadPool(4);
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final long DISK_MAX = 80L << 20;
    private static volatile boolean pruned = false;

    private Images() {
    }

    private static String key(String url, int w) {
        return w + "|" + url;
    }

    static Bitmap cached(String url, int maxW) {
        return url == null ? null : MEM.get(key(url, maxW));
    }

    static void load(ImageView v, String url, int maxW) {
        load(v, url, maxW, null);
    }

    static void load(final ImageView v, final String url, final int maxW, final Runnable done) {
        if (url == null || url.isEmpty()) {
            v.setTag(R.id.img_url, null);
            v.setImageDrawable(null);
            if (done != null) {
                done.run();
            }
            return;
        }
        if (url.equals(v.getTag(R.id.img_url)) && v.getDrawable() != null) {
            if (done != null) {
                done.run();
            }
            return;
        }
        v.setTag(R.id.img_url, url);
        Bitmap b = MEM.get(key(url, maxW));
        if (b != null) {
            v.setImageBitmap(b);
            v.setAlpha(1f);
            if (done != null) {
                done.run();
            }
            return;
        }
        v.setImageDrawable(null);
        final Context app = v.getContext().getApplicationContext();
        POOL.execute(() -> {
            final Bitmap bm = get(app, url, maxW);
            MAIN.post(() -> {
                if (!url.equals(v.getTag(R.id.img_url))) {
                    return;
                }
                if (bm != null) {
                    v.setImageBitmap(bm);
                    if (K.motion()) {
                        v.setAlpha(0f);
                        v.animate().alpha(1f).setDuration(220).start();
                    }
                }
                if (done != null) {
                    done.run();
                }
            });
        });
    }

    /** Blocking (call off the main thread): memory, disk, then the network. */
    static Bitmap get(Context c, String url, int maxW) {
        if (url == null || url.isEmpty()) {
            return null;
        }
        String k = key(url, maxW);
        Bitmap b = MEM.get(k);
        if (b != null) {
            return b;
        }
        File f = file(c, url);
        byte[] data = f.exists() ? read(f) : null;
        if (data == null) {
            data = Api.imageBytes(c, url);
            if (data != null) {
                write(f, data);
            }
        }
        if (data == null) {
            return null;
        }
        b = decode(data, maxW);
        if (b != null) {
            MEM.put(k, b);
        }
        prune(c);
        return b;
    }

    private static Bitmap decode(byte[] data, int maxW) {
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(data, 0, data.length, o);
        int sample = 1;
        while (maxW > 0 && o.outWidth / (sample * 2) >= maxW) {
            sample *= 2;
        }
        o.inJustDecodeBounds = false;
        o.inSampleSize = sample;
        Bitmap b = BitmapFactory.decodeByteArray(data, 0, data.length, o);
        if (b == null || maxW <= 0 || b.getWidth() <= maxW) {
            return b;
        }
        Bitmap s = Bitmap.createScaledBitmap(b, maxW, Math.max(1, Math.round(maxW * (b.getHeight() / (float) b.getWidth()))), true);
        if (s != b) {
            b.recycle();
        }
        return s;
    }

    private static File file(Context c, String url) {
        File dir = new File(c.getCacheDir(), "img");
        if (!dir.exists()) {
            dir.mkdirs();
        }
        return new File(dir, sha1(url));
    }

    private static String sha1(String s) {
        try {
            byte[] d = MessageDigest.getInstance("SHA-1").digest(s.getBytes("UTF-8"));
            StringBuilder b = new StringBuilder();
            for (byte x : d) {
                b.append(String.format("%02x", x));
            }
            return b.toString();
        } catch (Exception e) {
            return Integer.toHexString(s.hashCode());
        }
    }

    private static byte[] read(File f) {
        try (FileInputStream in = new FileInputStream(f)) {
            byte[] data = new byte[(int) f.length()];
            int off = 0, n;
            while (off < data.length && (n = in.read(data, off, data.length - off)) > 0) {
                off += n;
            }
            f.setLastModified(System.currentTimeMillis());
            return off == data.length ? data : null;
        } catch (IOException e) {
            return null;
        }
    }

    private static void write(File f, byte[] data) {
        try (FileOutputStream out = new FileOutputStream(f)) {
            out.write(data);
        } catch (IOException ignored) {
            // the cache is a nicety
        }
    }

    /** Keeps the disk cache under 80 MB, oldest first. Once per run. */
    private static void prune(Context c) {
        if (pruned) {
            return;
        }
        pruned = true;
        File[] files = new File(c.getCacheDir(), "img").listFiles();
        if (files == null) {
            return;
        }
        long total = 0;
        for (File f : files) {
            total += f.length();
        }
        if (total <= DISK_MAX) {
            return;
        }
        Arrays.sort(files, Comparator.comparingLong(File::lastModified));
        for (File f : files) {
            if (total <= DISK_MAX * 3 / 4) {
                break;
            }
            total -= f.length();
            f.delete();
        }
    }
}
