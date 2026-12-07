package vn.deskmate.mini;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Everything the page hands to the app is cleaned here first: the page is local, but the values end up in web addresses,
 * alarms, spoken sentences and requests to the robot. Strings are made printable and short; settings that are not on the
 * list are dropped; the robot's address must look like a host name or number.
 */
public final class Sanitize {
    private Sanitize() { }

    private static final Pattern HIDDEN = Pattern.compile(
            "[\\u0000-\\u0008\\u000b-\\u001f\\u007f-\\u009f\\u200b-\\u200f\\u202a-\\u202e\\u2066-\\u2069\\ufeff]");
    private static final Pattern HOST = Pattern.compile("^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$");
    private static final Pattern TIME = Pattern.compile("^([01]\\d|2[0-3]):[0-5]\\d$");

    /** One line: hidden and control characters out, spaces tidied, at most max characters. */
    public static String text(String s, int max) {
        if (s == null) return "";
        String t = HIDDEN.matcher(s).replaceAll(" ").trim().replaceAll("\\s+", " ");
        return cut(t, max);
    }

    /** Several lines (the memory): line breaks stay, other control characters go. */
    public static String block(String s, int max) {
        if (s == null) return "";
        String t = HIDDEN.matcher(s.replace("\r", "").replace("\n", "\uE000")).replaceAll("").replace('\uE000', '\n');
        StringBuilder out = new StringBuilder();
        for (String line : t.split("\n", -1)) out.append(out.length() > 0 ? "\n" : "").append(line.replaceAll("\\s+$", ""));
        return cut(out.toString().trim(), max);
    }

    private static String cut(String t, int max) {
        return t.length() <= max ? t : t.substring(0, t.offsetByCodePoints(0, Math.min(max, t.codePointCount(0, t.length()))));
    }

    /** The robot's address as typed ("http://reachy-mini.local:8000/" is accepted) or "" if it is not a plausible host. */
    public static String host(String s) {
        if (s == null) return "";
        String h = s.trim().replaceFirst("^(?i)https?://", "").replaceAll("[:/?#].*$", "");
        return HOST.matcher(h).matches() ? h : "";
    }

    private static final Pattern MAC = Pattern.compile("^([0-9A-F]{2}:){5}[0-9A-F]{2}$");
    private static final Pattern PIN = Pattern.compile("^[A-Za-z0-9]{4,8}$");

    /** A Bluetooth address as "AA:BB:CC:DD:EE:FF", or "". */
    public static String bleAddress(String s) {
        String t = s == null ? "" : s.trim().toUpperCase(java.util.Locale.ROOT);
        return MAC.matcher(t).matches() ? t : "";
    }

    /** The code printed on the robot (a few letters and digits), or "". */
    public static String pin(String s) {
        String t = s == null ? "" : s.trim();
        return PIN.matcher(t).matches() ? t : "";
    }

    /** "HH:mm" or "". */
    public static String time(String s) {
        return s != null && TIME.matcher(s.trim()).matches() ? s.trim() : "";
    }

    /** A Wi-Fi or login password is passed on untouched: it only has to be a printable string of sensible length. */
    public static boolean secret(String s, int min, int max) {
        return s != null && s.length() >= min && s.length() <= max && !HIDDEN.matcher(s).find();
    }

    private static final Set<String> MUSIC_PATHS = new HashSet<>(Arrays.asList(
            "/status", "/play", "/pause", "/resume", "/stop", "/volume", "/talk",
            "/memory/get", "/memory/set", "/memory/reset",
            "/wifi/status", "/wifi/scan", "/wifi/connect", "/settings/get", "/settings/set", "/prompt/get", "/prompt/set", "/hush", "/profile/ask",
            "/telegram/get", "/telegram/token", "/telegram/code", "/telegram/remove", "/telegram/test",
            "/admin/stats", "/admin/test", "/admin/password"));

    /** Only requests the app itself makes may be sent on to the robot. */
    public static boolean musicPath(String path) {
        return path != null && MUSIC_PATHS.contains(path);
    }

    /** The settings the page may save, cleaned; everything else (including the pairing code) is dropped. */
    public static JSONObject saved(JSONObject in) throws JSONException {
        JSONObject out = new JSONObject();
        for (String key : new String[]{"keepConnection", "scheduleOn", "alsoPhone", "onboarded"})
            if (in.has(key)) out.put(key, in.optBoolean(key));
        if (in.has("name")) out.put("name", text(in.optString("name"), 40));
        if (in.has("robotHost") && !host(in.optString("robotHost")).isEmpty()) out.put("robotHost", host(in.optString("robotHost")));
        for (String key : new String[]{"wakeTime", "sleepTime"})
            if (in.has(key) && !time(in.optString(key)).isEmpty()) out.put(key, time(in.optString(key)));
        if (in.has("textSize")) out.put("textSize", Math.max(80, Math.min(180, in.optInt("textSize", 100))));
        if (in.has("stayAwakeMinutes")) out.put("stayAwakeMinutes", Math.max(5, Math.min(240, in.optInt("stayAwakeMinutes", 10))));
        for (String key : new String[]{"ttsEngine", "ttsVoice"})
            if (in.has(key)) out.put(key, text(in.optString(key), 120));
        if (in.has("reminders")) {
            JSONArray clean = new JSONArray();
            JSONArray list = in.optJSONArray("reminders");
            for (int i = 0; list != null && i < list.length() && clean.length() < 50; i++) {
                JSONObject r = list.optJSONObject(i);
                if (r == null) continue;
                String when = time(r.optString("time")), medicine = text(r.optString("medicine"), 80), note = text(r.optString("note"), 150);
                String spoken = medicine.isEmpty() ? note : "Uống thuốc " + medicine + (note.isEmpty() ? "" : ", " + note);
                if (when.isEmpty() || spoken.isEmpty()) continue;
                clean.put(new JSONObject().put("time", when).put("text", cut(spoken, 250)).put("medicine", medicine).put("note", note));
            }
            out.put("reminders", clean);
        }
        return out;
    }
}
