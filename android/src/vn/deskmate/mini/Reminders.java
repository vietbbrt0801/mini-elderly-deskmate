package vn.deskmate.mini;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.Calendar;
import java.util.HashSet;
import java.util.Iterator;
import java.util.Set;

/**
 * The alarm engine. The phone keeps the schedule with exact alarms; the robot does the alarming
 * (wakes, speaks, waves), with the phone as the fallback.
 */
final class Reminders {
    static final int MAX_TRIES = 3;
    static final int REPEAT_MINUTES = 5;

    private Reminders() { }

    static String key(JSONObject r) {
        return r.optString("time") + "|" + r.optString("text");
    }

    private static PendingIntent intent(Context c, String kind, String key) {
        Intent i = new Intent(c, AlarmReceiver.class)
                .setData(Uri.fromParts("deskmate", kind + "/" + key, null))
                .putExtra("kind", kind)
                .putExtra("key", key);
        return PendingIntent.getBroadcast(c, 0, i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static void at(Context c, long when, PendingIntent op) {
        AlarmManager am = c.getSystemService(AlarmManager.class);
        PendingIntent show = PendingIntent.getActivity(c, 1, new Intent(c, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        try {
            am.setAlarmClock(new AlarmManager.AlarmClockInfo(when, show), op);
        } catch (SecurityException e) {
            // Exact alarms were turned off in the phone's settings: still ring, possibly late.
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, when, op);
        }
    }

    private static long next(int minuteOfDay) {
        Calendar t = Calendar.getInstance();
        t.set(Calendar.HOUR_OF_DAY, minuteOfDay / 60);
        t.set(Calendar.MINUTE, minuteOfDay % 60);
        t.set(Calendar.SECOND, 0);
        t.set(Calendar.MILLISECOND, 0);
        if (t.getTimeInMillis() <= System.currentTimeMillis() + 1000) t.add(Calendar.DAY_OF_MONTH, 1);
        return t.getTimeInMillis();
    }

    /** Re-creates the daily alarms from the saved list and cancels ones that were removed. */
    static synchronized void scheduleAll(Context c) {
        Core core = Core.get(c);
        Set<String> old = new HashSet<>(core.prefs().getStringSet("alarms", new HashSet<>()));
        Set<String> now = new HashSet<>();
        JSONArray list = core.data().optJSONArray("reminders");
        for (int i = 0; list != null && i < list.length(); i++) {
            JSONObject r = list.optJSONObject(i);
            int m = Core.minutes(r.optString("time"), -1);
            if (m < 0) continue;
            now.add(key(r));
            at(c, next(m), intent(c, "daily", key(r)));
        }
        old.removeAll(now);
        AlarmManager am = c.getSystemService(AlarmManager.class);
        for (String k : old) {
            am.cancel(intent(c, "daily", k));
            am.cancel(intent(c, "repeat", k));
            setPending(core, k, -1);
        }
        core.prefs().edit().putStringSet("alarms", now).apply();
    }

    // ---- reminders waiting for an answer --------------------------------------

    static synchronized JSONObject pending(Core core) {
        try {
            return new JSONObject(core.prefs().getString("pending", "{}"));
        } catch (JSONException e) {
            return new JSONObject();
        }
    }

    /** tries < 0 removes the entry. */
    private static synchronized void setPending(Core core, String key, int tries) {
        try {
            JSONObject p = pending(core);
            if (tries < 0) p.remove(key);
            else p.put(key, tries);
            core.prefs().edit().putString("pending", p.toString()).apply();
        } catch (JSONException ignored) {
        }
    }

    static String firstPending(Core core) {
        JSONObject p = pending(core);
        for (Iterator<String> it = p.keys(); it.hasNext(); ) {
            String k = it.next();
            if (p.optInt(k) > 0) return k; // 0 means snoozed: not on screen yet
        }
        return null;
    }

    private static String textOf(String key) {
        return key.substring(key.indexOf('|') + 1);
    }

    /** Runs on a background thread inside the foreground service. */
    static void deliver(Context c, String kind, String key) {
        Core core = Core.get(c);
        if ("daily".equals(kind)) {
            if (!core.prefs().getStringSet("alarms", new HashSet<>()).contains(key)) return;
            at(c, next(Core.minutes(key.substring(0, key.indexOf('|')), 0)), intent(c, "daily", key));
            setPending(core, key, 0);
        }
        JSONObject p = pending(core);
        if (!p.has(key)) return; // already answered
        int tries = p.optInt(key) + 1;
        setPending(core, key, tries);
        // Schedule the follow-up first, so a failure while speaking cannot lose it.
        at(c, System.currentTimeMillis() + REPEAT_MINUTES * 60000L, intent(c, "repeat", key));

        if (tries > MAX_TRIES) {
            c.getSystemService(AlarmManager.class).cancel(intent(c, "repeat", key));
            setPending(core, key, -1);
            core.log("Không trả lời: " + textOf(key));
            JSONObject d = core.data();
            if (d.optBoolean("tellRelatives")) {
                int sent = Net.telegram(core, "⏰ " + d.optString("name") + " chưa trả lời lời nhắc “" + textOf(key)
                        + "” (" + Net.now() + "). Gia đình gọi hỏi thăm nhé.");
                core.log("Báo người thân (không trả lời): " + sent + " tin");
            }
            return;
        }
        // Keep the robot awake long enough to be answered, even outside its awake hours.
        core.extend(Math.max(REPEAT_MINUTES, core.data().optInt("stayAwakeMinutes", 10)));
        if (!pending(core).has(key)) return; // answered while the robot was waking
        boolean onRobot = core.say("Đến giờ rồi ạ. " + textOf(key), true, true);
        core.log("Nhắc lần " + tries + (onRobot ? " (robot): " : " (điện thoại): ") + textOf(key));
    }

    /** The user's own answer. "Done" is self-reported: nothing checks that medicine was taken. */
    static void answer(Context c, String key, boolean done) {
        Core core = Core.get(c);
        core.voice.stop();
        AlarmManager am = c.getSystemService(AlarmManager.class);
        am.cancel(intent(c, "repeat", key));
        c.getSystemService(android.app.NotificationManager.class).cancel(RobotService.ALERT);
        if (done) {
            setPending(core, key, -1);
            core.log("Đã làm (tự báo): " + textOf(key));
        } else {
            // "Not yet" counts as an answer: remind again later without using up the tries.
            setPending(core, key, 0);
            at(c, System.currentTimeMillis() + 10 * 60000L, intent(c, "repeat", key));
            core.log("Chưa làm, nhắc lại sau 10 phút: " + textOf(key));
        }
    }

    /** After a phone restart, one-off repeat alarms are gone: set them again. */
    static void restorePending(Context c) {
        Core core = Core.get(c);
        Iterator<String> it = pending(core).keys();
        while (it.hasNext()) {
            at(c, System.currentTimeMillis() + 60000L, intent(c, "repeat", it.next()));
        }
    }
}
