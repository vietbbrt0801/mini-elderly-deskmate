package vn.deskmate.mini;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Talks to the Reachy Mini daemon HTTP API. Plain Java (no Android classes) so it can be
 * tested on a computer against the simulator.
 *
 * Plain HTTP requests do not take the robot's "app slot", so using them never starts the
 * daemon's return-to-sleep timer. Sleep here only moves the robot and releases the motors:
 * the daemon and Wi-Fi stay up. This class never calls /daemon/stop.
 */
public class RobotClient {
    public enum State { OFFLINE, STOPPED, ASLEEP, AWAKE }

    private static final int CONNECT_MS = 3000;
    private static final int READ_MS = 8000;
    private volatile String base;

    public RobotClient(String host) { setHost(host); }

    public void setHost(String host) {
        String h = host == null ? "" : host.trim().replaceFirst("^(?i)https?://", "").replaceAll("[/?#].*$", "");
        if (!h.matches("^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(:\\d{1,5})?$")) h = "reachy-mini.local";
        if (!h.matches(".*:\\d+$")) h = h + ":8000";
        base = "http://" + h + "/api";
    }

    public String baseUrl() { return base; }

    // ---- state -------------------------------------------------------------

    public State state() {
        try {
            String daemon = field(get("/daemon/status"), "state");
            if (!"running".equals(daemon)) return State.STOPPED;
            return "disabled".equals(field(get("/motors/status"), "mode")) ? State.ASLEEP : State.AWAKE;
        } catch (IOException e) {
            return State.OFFLINE;
        }
    }

    /** True when no app or remote session on the robot is using it. */
    public boolean isFree() {
        try {
            return "free".equals(field(get("/daemon/robot-app-lock-status"), "state"));
        } catch (HttpError e) {
            return true; // older daemons do not have this route
        } catch (IOException e) {
            return false;
        }
    }

    // ---- wake and sleep ----------------------------------------------------

    /** Wakes the robot from any state. The motors must be enabled first: wake_up alone does not do it. */
    public void wake() throws IOException, InterruptedException {
        State s = state();
        if (s == State.OFFLINE) throw new IOException("robot offline");
        if (s == State.STOPPED) {
            long end = System.currentTimeMillis() + 45000;
            while (true) {
                try {
                    post("/daemon/start?wake_up=false", null);
                    break;
                } catch (HttpError e) {
                    // 409: the daemon is still finishing a stop or start.
                    if (e.code != 409 || System.currentTimeMillis() > end) throw e;
                    Thread.sleep(1000);
                }
            }
            while ((s = state()) == State.STOPPED || s == State.OFFLINE) {
                if (System.currentTimeMillis() > end) throw new IOException("daemon did not start");
                Thread.sleep(1000);
            }
        }
        if (s == State.AWAKE) return;
        post("/motors/set_mode/enabled", null);
        post("/move/play/wake_up", null);
        waitForMoves(15000);
    }

    /** Sleep pose with motors off. The connection stays up. */
    public void sleep() throws IOException, InterruptedException {
        if (state() != State.AWAKE) return;
        post("/media/tracking/disable", null, true);
        post("/move/play/goto_sleep", null);
        waitForMoves(20000);
        // goto_sleep releases the motors itself, a moment after the move finishes.
        long end = System.currentTimeMillis() + 8000;
        while (state() == State.AWAKE && System.currentTimeMillis() < end) Thread.sleep(500);
    }

    public void waitForMoves(long timeoutMs) throws IOException, InterruptedException {
        long end = System.currentTimeMillis() + timeoutMs;
        Thread.sleep(400);
        while (System.currentTimeMillis() < end) {
            if ("[]".equals(get("/move/running").trim())) return;
            Thread.sleep(300);
        }
    }

    // ---- gestures and sound ------------------------------------------------

    public void antennas(double left, double right, double seconds) throws IOException {
        post("/move/goto", "{\"antennas\":[" + left + "," + right + "],\"duration\":" + seconds
                + ",\"interpolation\":\"minjerk\"}");
    }

    /** A short antenna wave used with reminders and as an exercise pace cue. */
    public void wiggle() throws IOException, InterruptedException {
        double[][] steps = {{0.6, -0.6}, {-0.2, 0.2}, {0.6, -0.6}, {-0.17, 0.17}};
        for (double[] p : steps) {
            antennas(p[0], p[1], 0.35);
            Thread.sleep(450);
        }
    }

    /** Uploads a sound file to the robot and plays it on the robot's speaker. */
    public void playSound(String name, byte[] data) throws IOException {
        String boundary = "----deskmate" + System.nanoTime();
        ByteArrayOutputStream body = new ByteArrayOutputStream();
        body.write(("--" + boundary + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\"" + name
                + "\"\r\nContent-Type: audio/wav\r\n\r\n").getBytes(StandardCharsets.UTF_8));
        body.write(data);
        body.write(("\r\n--" + boundary + "--\r\n").getBytes(StandardCharsets.UTF_8));
        request("POST", "/media/sounds/upload", body.toByteArray(), "multipart/form-data; boundary=" + boundary);
        post("/media/play_sound", "{\"file\":\"" + name + "\"}");
    }

    /** Daemon-side head tracking (uses the camera on the robot). Only call with the user's consent. */
    public void tracking(boolean on) throws IOException {
        post("/media/tracking/" + (on ? "enable" : "disable"), on ? "{\"weight\":1.0}" : null);
    }

    // ---- HTTP --------------------------------------------------------------

    public static class HttpError extends IOException {
        public final int code;
        HttpError(int code, String msg) { super("HTTP " + code + " " + msg); this.code = code; }
    }

    public String get(String path) throws IOException { return request("GET", path, null, null); }

    public String post(String path, String json) throws IOException {
        return request("POST", path, json == null ? null : json.getBytes(StandardCharsets.UTF_8), "application/json");
    }

    private void post(String path, String json, boolean ignoreHttpError) throws IOException {
        try {
            post(path, json);
        } catch (HttpError e) {
            if (!ignoreHttpError) throw e;
        }
    }

    private String request(String method, String path, byte[] body, String type) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(base + path).openConnection();
        try {
            c.setConnectTimeout(CONNECT_MS);
            c.setReadTimeout(READ_MS);
            c.setRequestMethod(method);
            if ("POST".equals(method)) {
                c.setDoOutput(true);
                if (body != null) c.setRequestProperty("Content-Type", type);
                byte[] b = body == null ? new byte[0] : body;
                c.setFixedLengthStreamingMode(b.length);
                try (OutputStream o = c.getOutputStream()) { o.write(b); }
            }
            int code = c.getResponseCode();
            String text = read(code < 400 ? c.getInputStream() : c.getErrorStream());
            if (code >= 400) throw new HttpError(code, text);
            return text;
        } finally {
            c.disconnect();
        }
    }

    private static String read(InputStream in) throws IOException {
        if (in == null) return "";
        try (InputStream i = in) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            for (int n; (n = i.read(buf)) > 0; ) out.write(buf, 0, n);
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    /** First string value of a top-level-looking JSON field. Enough for the status routes. */
    static String field(String json, String name) {
        Matcher m = Pattern.compile("\"" + name + "\"\\s*:\\s*\"([^\"]*)\"").matcher(json);
        return m.find() ? m.group(1) : null;
    }
}
