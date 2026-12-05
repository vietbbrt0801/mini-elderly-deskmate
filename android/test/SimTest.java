import vn.deskmate.mini.RobotClient;
import vn.deskmate.mini.WakePolicy;
import vn.deskmate.mini.RobotClient.State;
import vn.deskmate.mini.WakePolicy.Action;
import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;

/** Runs the app's robot code against a daemon (normally the mockup simulator). Usage: SimTest host:port [idleSeconds] */
public class SimTest {
    static int failed = 0;

    static void check(String name, boolean ok) {
        System.out.println((ok ? "PASS  " : "FAIL  ") + name);
        if (!ok) failed++;
    }

    static byte[] tone() throws Exception {
        int rate = 16000, n = rate / 4;
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        DataOutputStream d = new DataOutputStream(b);
        d.writeBytes("RIFF"); d.writeInt(Integer.reverseBytes(36 + n * 2)); d.writeBytes("WAVEfmt ");
        d.writeInt(Integer.reverseBytes(16)); d.writeShort(Short.reverseBytes((short) 1)); d.writeShort(Short.reverseBytes((short) 1));
        d.writeInt(Integer.reverseBytes(rate)); d.writeInt(Integer.reverseBytes(rate * 2));
        d.writeShort(Short.reverseBytes((short) 2)); d.writeShort(Short.reverseBytes((short) 16));
        d.writeBytes("data"); d.writeInt(Integer.reverseBytes(n * 2));
        for (int i = 0; i < n; i++) d.writeShort(Short.reverseBytes((short) (3000 * Math.sin(2 * Math.PI * 440 * i / rate))));
        return b.toByteArray();
    }

    static void policy() {
        long t = 1_000_000_000L;
        WakePolicy p = new WakePolicy();
        check("policy: nothing to do by default", p.decide(t, 600, State.ASLEEP, true) == Action.NONE);
        p.scheduleOn = true;
        check("policy: schedule wakes inside window", p.decide(t, 600, State.ASLEEP, true) == Action.WAKE);
        check("policy: no immediate retry", p.decide(t + 1000, 600, State.ASLEEP, true) == Action.NONE);
        check("policy: retries later (survives robot reboot)", p.decide(t + 30000, 600, State.STOPPED, true) == Action.WAKE);
        check("policy: leaves a busy robot alone", p.decide(t + 90000, 600, State.ASLEEP, false) == Action.NONE);
        check("policy: offline does nothing", p.decide(t + 90000, 600, State.OFFLINE, true) == Action.NONE);
        check("policy: sleeps at sleep time", p.decide(t + 100000, 1260, State.AWAKE, true) == Action.SLEEP);
        check("policy: sleeps only once", p.decide(t + 130000, 1261, State.AWAKE, true) == Action.NONE);
        p = new WakePolicy(); p.scheduleOn = true; p.decide(t, 600, State.AWAKE, true);
        p.holdAsleep(t, 600);
        check("policy: manual sleep beats schedule", p.decide(t + 1000, 600, State.AWAKE, true) == Action.SLEEP);
        check("policy: stays asleep during hold", p.decide(t + 60000, 601, State.ASLEEP, true) == Action.NONE);
        p = new WakePolicy(); p.holdAwake(t, 10); p.extend(t, 30);
        check("policy: extend adds time", p.holdUntil == t + 40 * 60000L);
        check("policy: still awake at 39 min", p.shouldBeAwake(t + 39 * 60000L, 0));
        p.decide(t + 39 * 60000L, 0, State.AWAKE, true);
        check("policy: sleeps after hold ends", p.decide(t + 41 * 60000L, 0, State.AWAKE, true) == Action.SLEEP);
        p = new WakePolicy(); p.holdAwake(t, 0);
        check("policy: 'until told' never expires", p.shouldBeAwake(t + 90L * 86400000L, 0));
        p = new WakePolicy(); p.wakeMinute = 22 * 60; p.sleepMinute = 6 * 60;
        check("policy: window across midnight", p.inWindow(23 * 60) && p.inWindow(60) && !p.inWindow(12 * 60));
    }

    public static void main(String[] args) throws Exception {
        policy();
        RobotClient r = new RobotClient(args[0]);
        int idle = args.length > 1 ? Integer.parseInt(args[1]) : 30;
        check("daemon reachable", r.state() != State.OFFLINE);
        check("robot free", r.isFree());
        r.wake();
        check("wake -> AWAKE", r.state() == State.AWAKE);
        r.wiggle();
        r.waitForMoves(5000);
        check("wiggle accepted", true);
        try { r.playSound("deskmate_test.wav", tone()); check("upload + play sound accepted", true); }
        catch (Exception e) { System.out.println("      " + e.getMessage()); check("upload + play sound accepted", false); }
        try { check("sound stored on robot", r.get("/media/sounds").contains("deskmate_test.wav")); }
        catch (Exception e) { check("sound stored on robot", false); }
        r.sleep();
        check("sleep -> ASLEEP", r.state() == State.ASLEEP);
        System.out.println("      waiting " + idle + " s while asleep...");
        boolean held = true;
        for (int i = 0; i < idle / 5; i++) { Thread.sleep(5000); held &= r.state() == State.ASLEEP; }
        check("connection stays up while asleep (" + idle + " s)", held);
        r.wake();
        check("wake again from sleep", r.state() == State.AWAKE);
        // Restarting a stopped backend cannot be tested on the mockup simulator: in SDK 1.15.0 the
        // /daemon/start route does not pass the mockup flag on, so it looks for real motors.
        r.sleep();
        check("sleep again", r.state() == State.ASLEEP);
        check("offline host reports OFFLINE", new RobotClient("127.0.0.1:1").state() == State.OFFLINE);
        System.out.println(failed == 0 ? "ALL PASSED" : failed + " FAILED");
        System.exit(failed == 0 ? 0 : 1);
    }
}
