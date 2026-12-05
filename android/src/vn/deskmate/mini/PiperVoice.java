package vn.deskmate.mini;

import android.content.Context;
import android.content.res.AssetManager;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.util.Log;

import com.k2fsa.sherpa.onnx.GeneratedAudio;
import com.k2fsa.sherpa.onnx.OfflineTts;
import com.k2fsa.sherpa.onnx.OfflineTtsConfig;
import com.k2fsa.sherpa.onnx.OfflineTtsModelConfig;
import com.k2fsa.sherpa.onnx.OfflineTtsVitsModelConfig;

import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;

/** The Piper Vietnamese voice that ships inside the app. Everything runs on the phone. */
final class PiperVoice {
    private static final String TAG = "Deskmate/Piper";
    /** Raise when the bundled voice files change, so they are copied out again. */
    private static final String VERSION = "vais1000-1";
    private static final float SPEED = 0.85f; // same as the samples made on the Mac

    private final Context context;
    private OfflineTts tts;
    private boolean failed;
    private volatile AudioTrack track;
    private volatile boolean stopped;

    PiperVoice(Context c) {
        context = c;
    }

    /** Loads the voice on first use (several seconds). False if it cannot run on this phone. */
    synchronized boolean ensure() {
        if (tts != null) return true;
        if (failed) return false;
        try {
            File dir = new File(context.getFilesDir(), "piper");
            File marker = new File(dir, ".version");
            if (!marker.exists() || !VERSION.equals(read(marker))) {
                deleteTree(dir);
                copyAssets(context.getAssets(), "piper", dir);
                try (OutputStream o = new FileOutputStream(marker)) {
                    o.write(VERSION.getBytes("UTF-8"));
                }
            }
            tts = new OfflineTts(OfflineTtsConfig.builder().setModel(OfflineTtsModelConfig.builder()
                    .setVits(OfflineTtsVitsModelConfig.builder()
                            .setModel(new File(dir, "model.onnx").getPath())
                            .setTokens(new File(dir, "tokens.txt").getPath())
                            .setDataDir(new File(dir, "espeak-ng-data").getPath())
                            .build())
                    .setNumThreads(2).setDebug(false).setProvider("cpu").build()).build());
            return true;
        } catch (Throwable t) { // includes UnsatisfiedLinkError on a phone type the library was not built for
            Log.e(TAG, "Piper could not start", t);
            failed = true;
            return false;
        }
    }

    /** 16-bit mono samples for the text, sentence by sentence. Null if Piper is not available. */
    private short[] pcm(String text, int[] rateOut) {
        if (!ensure()) return null;
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        int rate = 22050;
        synchronized (this) {
            for (String sentence : text.split("(?<=[.!?。])\\s+")) {
                if (sentence.trim().isEmpty()) continue;
                GeneratedAudio a = tts.generate(sentence, 0, SPEED);
                rate = a.getSampleRate();
                for (float f : a.getSamples()) {
                    int v = Math.round(Math.max(-1f, Math.min(1f, f)) * 32767f);
                    out.write(v & 0xff);
                    out.write((v >> 8) & 0xff);
                }
                for (int i = 0; i < (int) (rate * 0.15) * 2; i++) out.write(0);
            }
        }
        byte[] b = out.toByteArray();
        short[] s = new short[b.length / 2];
        for (int i = 0; i < s.length; i++) s[i] = (short) ((b[2 * i] & 0xff) | (b[2 * i + 1] << 8));
        rateOut[0] = rate;
        return s.length == 0 ? null : s;
    }

    /** A WAV file of the speech, for the robot's speaker. */
    byte[] wav(String text) throws IOException {
        int[] rate = new int[1];
        short[] s = pcm(text, rate);
        if (s == null) return null;
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        DataOutputStream d = new DataOutputStream(b);
        d.writeBytes("RIFF"); d.writeInt(Integer.reverseBytes(36 + s.length * 2)); d.writeBytes("WAVEfmt ");
        d.writeInt(Integer.reverseBytes(16)); d.writeShort(Short.reverseBytes((short) 1));
        d.writeShort(Short.reverseBytes((short) 1)); d.writeInt(Integer.reverseBytes(rate[0]));
        d.writeInt(Integer.reverseBytes(rate[0] * 2)); d.writeShort(Short.reverseBytes((short) 2));
        d.writeShort(Short.reverseBytes((short) 16)); d.writeBytes("data");
        d.writeInt(Integer.reverseBytes(s.length * 2));
        for (short v : s) d.writeShort(Short.reverseBytes(v));
        return b.toByteArray();
    }

    /** Speaks through the phone's speaker (alarm volume). Returns once the speech has started. */
    boolean play(String text) {
        int[] rate = new int[1];
        short[] s = pcm(text, rate);
        if (s == null) return false;
        stop();
        stopped = false;
        AudioTrack t = new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                .setAudioFormat(new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(rate[0]).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                .setBufferSizeInBytes(s.length * 2)
                .setTransferMode(AudioTrack.MODE_STATIC).build();
        t.write(s, 0, s.length);
        track = t;
        t.play();
        new Thread(() -> {
            try {
                Thread.sleep(s.length * 1000L / rate[0] + 500);
            } catch (InterruptedException ignored) {
            }
            if (track == t) track = null;
            t.release();
        }, "piper-release").start();
        return true;
    }

    void stop() {
        stopped = true;
        AudioTrack t = track;
        track = null;
        if (t != null) {
            try {
                t.stop();
            } catch (IllegalStateException ignored) {
            }
        }
    }

    // ---- files -----------------------------------------------------------------

    private static String read(File f) throws IOException {
        try (InputStream in = new java.io.FileInputStream(f)) {
            ByteArrayOutputStream o = new ByteArrayOutputStream();
            byte[] buf = new byte[256];
            for (int n; (n = in.read(buf)) > 0; ) o.write(buf, 0, n);
            return o.toString("UTF-8");
        }
    }

    private static void deleteTree(File f) {
        File[] kids = f.listFiles();
        if (kids != null) for (File k : kids) deleteTree(k);
        f.delete();
    }

    private static void copyAssets(AssetManager am, String path, File to) throws IOException {
        String[] kids = am.list(path);
        if (kids != null && kids.length > 0) {
            to.mkdirs();
            for (String k : kids) copyAssets(am, path + "/" + k, new File(to, k));
        } else {
            to.getParentFile().mkdirs();
            try (InputStream in = am.open(path); OutputStream out = new FileOutputStream(to)) {
                byte[] buf = new byte[1 << 16];
                for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
            }
        }
    }
}
