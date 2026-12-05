package vn.deskmate.mini;

/**
 * Decides when the phone should wake the robot or put it to sleep. Plain Java so it can be tested.
 *
 * Two inputs: a daily schedule (wake time and sleep time), and a manual "hold" that wins over the
 * schedule until it expires. Waking is enforced while the robot should be awake (so it recovers
 * after a restart, a dropped link, or the daemon's own return-to-sleep). Sleeping is sent once,
 * when the robot should change from awake to asleep, so the app does not fight someone who wakes
 * the robot by hand later.
 */
public class WakePolicy {
    public enum Action { NONE, WAKE, SLEEP }

    public static final long FOREVER = Long.MAX_VALUE;
    static final long RETRY_MS = 20000;

    public boolean scheduleOn;
    public int wakeMinute = 6 * 60 + 30;
    public int sleepMinute = 21 * 60;

    /** null: no hold. TRUE: keep awake. FALSE: keep asleep. */
    public Boolean hold;
    public long holdUntil;

    private boolean wantedAwake;
    private boolean sleepPending;
    private long lastWakeTry = Long.MIN_VALUE / 2;

    public void holdAwake(long now, int minutes) {
        hold = true;
        holdUntil = minutes <= 0 ? FOREVER : now + minutes * 60000L;
        lastWakeTry = Long.MIN_VALUE / 2;
    }

    /** Adds time to the current awake period. */
    public void extend(long now, int minutes) {
        if (Boolean.TRUE.equals(hold) && holdUntil == FOREVER) return;
        long from = Boolean.TRUE.equals(hold) && holdUntil > now ? holdUntil : now;
        hold = true;
        holdUntil = from + minutes * 60000L;
    }

    /** Manual sleep. With a schedule on, it lasts until the next scheduled change. */
    public void holdAsleep(long now, int minuteOfDay) {
        hold = false;
        if (scheduleOn) {
            int next = inWindow(minuteOfDay) ? sleepMinute : wakeMinute;
            int ahead = Math.floorMod(next - minuteOfDay, 1440);
            holdUntil = now + (ahead == 0 ? 1440 : ahead) * 60000L;
        } else {
            holdUntil = FOREVER;
        }
        sleepPending = true;
    }

    /** Someone told the robot itself to sleep: same as a manual sleep, but there is nothing left to send. */
    public void sleptByVoice(long now, int minuteOfDay) {
        holdAsleep(now, minuteOfDay);
        sleepPending = false;
        wantedAwake = false;
    }

    public boolean inWindow(int minuteOfDay) {
        if (wakeMinute == sleepMinute) return false;
        if (wakeMinute < sleepMinute) return minuteOfDay >= wakeMinute && minuteOfDay < sleepMinute;
        return minuteOfDay >= wakeMinute || minuteOfDay < sleepMinute;
    }

    public boolean shouldBeAwake(long now, int minuteOfDay) {
        if (hold != null && now >= holdUntil) hold = null;
        if (hold != null) return hold;
        return scheduleOn && inWindow(minuteOfDay);
    }

    public Action decide(long now, int minuteOfDay, RobotClient.State state, boolean free) {
        boolean want = shouldBeAwake(now, minuteOfDay);
        if (wantedAwake && !want) sleepPending = true;
        if (want) sleepPending = false;
        wantedAwake = want;

        if (state == RobotClient.State.OFFLINE || !free) return Action.NONE;
        if (want) {
            if (state != RobotClient.State.AWAKE && now - lastWakeTry >= RETRY_MS) {
                lastWakeTry = now;
                return Action.WAKE;
            }
        } else if (sleepPending) {
            sleepPending = false;
            if (state == RobotClient.State.AWAKE) return Action.SLEEP;
        }
        return Action.NONE;
    }
}
