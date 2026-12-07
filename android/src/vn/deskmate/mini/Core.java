package vn.deskmate.mini;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.Date;
import java.util.Locale;

/** Shared state: saved settings, the robot client, the wake policy and "say this" with phone fallback. */
final class Core {
    private static Core instance;

    static synchronized Core get(Context c) {
        if (instance == null) instance = new Core(c.getApplicationContext());
        return instance;
    }

    final Context context;
    final RobotClient robot;
    final WakePolicy policy = new WakePolicy();
    final Voice voice;
    private final SharedPreferences prefs;
    /** One robot movement sequence at a time. */
    private final Object robotLock = new Object();
    volatile RobotClient.State lastState = RobotClient.State.OFFLINE;
    volatile boolean robotFree = true;

    private Core(Context c) {
        context = c;
        prefs = c.getSharedPreferences("deskmate", Context.MODE_PRIVATE);
        robot = new RobotClient(data().optString("robotHost"));
        voice = new Voice(c, data().optString("ttsEngine"), data().optString("ttsVoice"));
        applySettings();
        synchronized (policy) {
            if (prefs.contains("hold")) {
                policy.hold = prefs.getBoolean("hold", false);
                policy.holdUntil = prefs.getLong("holdUntil", 0);
            }
        }
    }

    // ---- saved data ----------------------------------------------------------

    synchronized JSONObject data() {
        try {
            JSONObject d = new JSONObject(prefs.getString("data", "{}"));
            def(d, "name", "ông bà");
            def(d, "robotHost", "reachy-mini.local");
            def(d, "keepConnection", true);
            def(d, "scheduleOn", false);
            def(d, "wakeTime", "06:30");
            def(d, "sleepTime", "21:00");
            def(d, "stayAwakeMinutes", 10);
            def(d, "alsoPhone", false);
            def(d, "reminders", new JSONArray());
            def(d, "musicToken", "");
            def(d, "ttsEngine", "");
            def(d, "ttsVoice", "");
            def(d, "log", new JSONArray());
            d.remove("apiKey"); // chat no longer runs on the phone
            d.remove("followFace");
            d.remove("telegramToken"); // Telegram messages were removed
            d.remove("relatives");
            d.remove("tellRelatives");
            return d;
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    private static void def(JSONObject d, String k, Object v) throws JSONException {
        if (!d.has(k)) d.put(k, v);
    }

    synchronized void save(JSONObject d) {
        prefs.edit().putString("data", d.toString()).apply();
    }

    synchronized void log(String what) {
        try {
            JSONObject d = data();
            JSONArray log = d.getJSONArray("log");
            log.put(new SimpleDateFormat("dd/MM HH:mm", Locale.US).format(new Date()) + "  " + what);
            while (log.length() > 100) log.remove(0);
            save(d);
        } catch (JSONException ignored) {
        }
    }

    SharedPreferences prefs() { return prefs; }

    /** Switches speech engine or voice and remembers the choice. */
    synchronized void chooseVoice(String engine, String voiceName) throws JSONException {
        JSONObject d = data();
        d.put("ttsEngine", engine).put("ttsVoice", voiceName);
        save(d);
        voice.load(engine, voiceName);
    }

    void applySettings() {
        JSONObject d = data();
        robot.setHost(d.optString("robotHost"));
        synchronized (policy) {
            policy.scheduleOn = d.optBoolean("scheduleOn");
            policy.wakeMinute = minutes(d.optString("wakeTime"), 390);
            policy.sleepMinute = minutes(d.optString("sleepTime"), 1260);
        }
    }

    static int minutes(String hhmm, int fallback) {
        if (hhmm == null || !hhmm.matches("([01]?\\d|2[0-3]):[0-5]\\d")) return fallback;
        String[] p = hhmm.split(":");
        return Integer.parseInt(p[0]) * 60 + Integer.parseInt(p[1]);
    }

    static int minuteOfDay() {
        Calendar c = Calendar.getInstance();
        return c.get(Calendar.HOUR_OF_DAY) * 60 + c.get(Calendar.MINUTE);
    }

    private void saveHold() {
        SharedPreferences.Editor e = prefs.edit();
        if (policy.hold == null) e.remove("hold").remove("holdUntil");
        else e.putBoolean("hold", policy.hold).putLong("holdUntil", policy.holdUntil);
        e.apply();
    }

    // ---- wake and sleep ------------------------------------------------------

    /** The background service is needed to keep the link, or to end a timed awake period. */
    boolean needsService() {
        if (data().optBoolean("keepConnection")) return true;
        synchronized (policy) {
            return Boolean.TRUE.equals(policy.hold) && policy.holdUntil != WakePolicy.FOREVER;
        }
    }

    /** minutes <= 0 keeps the robot awake until someone presses sleep. */
    boolean wakeFor(int minutes) {
        newVoiceSleep();                       // an older voice "sleep" must not cancel this
        synchronized (policy) {
            policy.holdAwake(System.currentTimeMillis(), minutes);
            saveHold();
        }
        return wakeNow();
    }

    boolean extend(int minutes) {
        newVoiceSleep();
        synchronized (policy) {
            policy.extend(System.currentTimeMillis(), minutes);
            saveHold();
        }
        return wakeNow();
    }

    /** Asks the robot to tell the family (Telegram) that a reminder got no answer. False if it could not. */
    boolean tellFamilyMissed(String text) {
        String token = data().optString("musicToken").trim();
        String host = Sanitize.host(data().optString("robotHost"));
        if (token.isEmpty() || host.isEmpty()) return false;
        java.net.HttpURLConnection c = null;
        try {
            c = (java.net.HttpURLConnection) new java.net.URL("http://" + host + ":8780/family/missed").openConnection();
            c.setConnectTimeout(4000);
            c.setReadTimeout(30000);
            c.setRequestMethod("POST");
            c.setRequestProperty("X-Token", token);
            c.setRequestProperty("Content-Type", "application/json");
            c.setDoOutput(true);
            try (java.io.OutputStream o = c.getOutputStream()) {
                o.write(new JSONObject().put("text", Sanitize.text(text, 200)).toString().getBytes("UTF-8"));
            }
            try (java.util.Scanner in = new java.util.Scanner(c.getInputStream(), "UTF-8")) {
                return new JSONObject(in.useDelimiter("\\A").next()).optBoolean("ok");
            }
        } catch (Exception e) {
            return false;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    /** True once for each time the robot was told by voice to sleep (the music service on the robot records it). */
    private boolean newVoiceSleep() {
        String token = data().optString("musicToken").trim();
        if (token.isEmpty()) return false;
        String host = Sanitize.host(data().optString("robotHost"));
        java.net.HttpURLConnection c = null;
        try {
            c = (java.net.HttpURLConnection) new java.net.URL("http://" + (host.isEmpty() ? "reachy-mini.local" : host)
                    + ":8780/status").openConnection();
            c.setConnectTimeout(3000);
            c.setReadTimeout(5000);
            c.setRequestProperty("X-Token", token);
            java.io.BufferedReader in = new java.io.BufferedReader(new java.io.InputStreamReader(c.getInputStream(), "UTF-8"));
            StringBuilder out = new StringBuilder();
            for (String line; (line = in.readLine()) != null; ) out.append(line);
            long at = new JSONObject(out.toString()).getJSONObject("status").optLong("slept");
            if (at == 0 || at == prefs.getLong("sleptSeen", 0)) return false;
            prefs.edit().putLong("sleptSeen", at).apply();
            return true;
        } catch (java.io.IOException | JSONException e) {
            return false;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    private boolean wakeNow() {
        if (!robot.isFree()) return false;
        synchronized (robotLock) {
            try {
                robot.wake();
                return true;
            } catch (Exception e) {
                return false;
            } finally {
                lastState = robot.state();
            }
        }
    }

    boolean sleepNow() {
        synchronized (policy) {
            policy.holdAsleep(System.currentTimeMillis(), minuteOfDay());
            saveHold();
        }
        return tick();
    }

    /** One pass of the keep-awake policy. Returns false if a command failed. */
    boolean tick() {
        RobotClient.State s = robot.state();
        boolean free = s != RobotClient.State.OFFLINE && robot.isFree();
        lastState = s;
        robotFree = free;
        boolean sleptByVoice = s != RobotClient.State.OFFLINE && newVoiceSleep();   // asked after reading the state
        WakePolicy.Action a;
        synchronized (policy) {
            if (sleptByVoice) policy.sleptByVoice(System.currentTimeMillis(), minuteOfDay());
            a = policy.decide(System.currentTimeMillis(), minuteOfDay(), s, free);
            saveHold();
        }
        if (a == WakePolicy.Action.NONE) return true;
        synchronized (robotLock) {
            try {
                if (a == WakePolicy.Action.WAKE) robot.wake();
                else robot.sleep();
                return true;
            } catch (Exception e) {
                return false;
            } finally {
                lastState = robot.state();
            }
        }
    }

    // ---- speech --------------------------------------------------------------

    /**
     * Says the text through the robot if it is awake and free. Returns true if the robot accepted it.
     * Otherwise the phone says it. "Accepted" does not prove it was audible in the room.
     */
    boolean say(String text, boolean wave, boolean urgent) {
        boolean onRobot = false;
        if (robot.state() == RobotClient.State.AWAKE && robot.isFree()) {
            synchronized (robotLock) {
                try {
                    byte[] wav = voice.synthesize(text);
                    if (wav != null) {
                        robot.playSound("deskmate.wav", wav);
                        onRobot = true;
                        if (wave) robot.wiggle();
                    }
                } catch (Exception ignored) {
                    // fall back to the phone below
                }
            }
        }
        if (!onRobot || (urgent && data().optBoolean("alsoPhone"))) {
            if (!voice.speakOnPhone(text) && urgent) voice.ring();
        }
        return onRobot;
    }
}
