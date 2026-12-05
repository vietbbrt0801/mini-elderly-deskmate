package vn.deskmate.mini;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.Ringtone;
import android.media.RingtoneManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** The phone's own Vietnamese text-to-speech, used for the phone speaker and to make files for the robot. */
final class Voice {
    private final Context context;
    private volatile TextToSpeech tts;
    private volatile CountDownLatch ready;
    private volatile String wantedVoice = "";
    private final PiperVoice piper;
    /** True when the bundled Piper voice is the chosen one (the default). */
    private volatile boolean usePiper = true;
    private final Map<String, CountDownLatch> waiting = new ConcurrentHashMap<>();
    private volatile boolean vietnamese;
    private Ringtone ringtone;

    Voice(Context c, String engine, String voiceName) {
        context = c;
        piper = new PiperVoice(c);
        load(engine, voiceName);
    }

    /** Starts the chosen speech engine ("" means the phone's default) and voice ("" means its default). */
    synchronized void load(String engine, String voiceName) {
        if (tts != null) tts.shutdown();
        usePiper = engine.isEmpty() || engine.equals("piper");
        if (usePiper) {
            engine = ""; // the phone's own engine is still started: it is the fallback and fills the lists
            voiceName = "";
        }
        wantedVoice = voiceName;
        vietnamese = false;
        CountDownLatch latch = new CountDownLatch(1);
        ready = latch;
        TextToSpeech.OnInitListener init = status -> new Handler(Looper.getMainLooper()).post(() -> {
            if (status == TextToSpeech.SUCCESS) setUp();
            latch.countDown();
        });
        tts = engine.isEmpty() ? new TextToSpeech(context, init) : new TextToSpeech(context, init, engine);
    }

    /** Installed speech engines and the current engine's Vietnamese voices. Not for the main thread. */
    JSONObject choices(String engine) throws JSONException {
        boolean ok = usable();
        JSONArray engines = new JSONArray();
        engines.put(new JSONObject().put("id", "piper").put("label", "Piper (trong ứng dụng, không cần mạng)"));
        for (TextToSpeech.EngineInfo e : tts.getEngines()) {
            engines.put(new JSONObject().put("id", e.name).put("label", e.label));
        }
        List<android.speech.tts.Voice> found = new ArrayList<>();
        Set<android.speech.tts.Voice> all = ok ? tts.getVoices() : null;
        if (all != null) {
            for (android.speech.tts.Voice v : all) {
                if ("vi".equals(v.getLocale().getLanguage())
                        && !v.getFeatures().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED)) found.add(v);
            }
        }
        Collections.sort(found, (x, y) -> x.getName().compareTo(y.getName()));
        JSONArray voices = new JSONArray();
        if (engine.isEmpty() || engine.equals("piper")) {
            voices.put(new JSONObject().put("id", "vais1000").put("network", false));
            return new JSONObject().put("ok", true).put("engine", "piper").put("vietnamese", true)
                    .put("engines", engines).put("voices", voices);
        }
        for (android.speech.tts.Voice v : found) {
            voices.put(new JSONObject().put("id", v.getName()).put("network", v.isNetworkConnectionRequired()));
        }
        return new JSONObject().put("ok", true)
                .put("engine", engine.isEmpty() ? tts.getDefaultEngine() : engine)
                .put("vietnamese", ok).put("engines", engines).put("voices", voices);
    }

    private void setUp() {
        vietnamese = tts.setLanguage(new Locale("vi", "VN")) >= TextToSpeech.LANG_AVAILABLE;
        Set<android.speech.tts.Voice> all = wantedVoice.isEmpty() ? null : tts.getVoices();
        if (all != null) {
            for (android.speech.tts.Voice v : all) {
                if (v.getName().equals(wantedVoice)) tts.setVoice(v);
            }
        }
        tts.setSpeechRate(0.85f);
        tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override public void onStart(String id) { }
            @Override public void onDone(String id) { finished(id); }
            @Override public void onError(String id) { finished(id); }
        });
    }

    private void finished(String id) {
        CountDownLatch l = waiting.remove(id);
        if (l != null) l.countDown();
    }

    /** Must not be called on the main thread. */
    private boolean usable() {
        try {
            return ready.await(8, TimeUnit.SECONDS) && vietnamese;
        } catch (InterruptedException e) {
            return false;
        }
    }

    boolean hasVietnamese() { return (usePiper && piper.ensure()) || usable(); }

    /** WAV bytes for the text, or null if the phone has no Vietnamese voice. */
    byte[] synthesize(String text) throws Exception {
        if (usePiper) {
            byte[] w = piper.wav(text);
            if (w != null) return w;
        }
        if (!usable()) return null;
        String id = "file" + System.nanoTime();
        File out = new File(context.getCacheDir(), id + ".wav");
        CountDownLatch done = new CountDownLatch(1);
        waiting.put(id, done);
        try {
            if (tts.synthesizeToFile(text, new Bundle(), out, id) != TextToSpeech.SUCCESS) return null;
            if (!done.await(20, TimeUnit.SECONDS) || out.length() < 100) return null;
            try (InputStream in = new FileInputStream(out)) {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                byte[] buf = new byte[8192];
                for (int n; (n = in.read(buf)) > 0; ) bytes.write(buf, 0, n);
                return bytes.toByteArray();
            }
        } finally {
            waiting.remove(id);
            out.delete();
        }
    }

    boolean speakOnPhone(String text) {
        if (usePiper && piper.play(text)) return true;
        if (!usable()) return false;
        tts.setAudioAttributes(new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build());
        return tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "say") == TextToSpeech.SUCCESS;
    }

    /** Last resort when there is no Vietnamese voice: the phone's alarm sound for a few seconds. */
    void ring() {
        Handler main = new Handler(Looper.getMainLooper());
        main.post(() -> {
            stop();
            ringtone = RingtoneManager.getRingtone(context, RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM));
            if (ringtone == null) return;
            ringtone.play();
            Ringtone r = ringtone;
            main.postDelayed(r::stop, 8000);
        });
    }

    void stop() {
        piper.stop();
        tts.stop();
        if (ringtone != null) ringtone.stop();
    }
}
