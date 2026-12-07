package vn.deskmate.mini;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** The screen: a local web page, plus the bridge that lets it use the robot, voice and phone. */
public class MainActivity extends Activity {
    private WebView web;
    private volatile int baseTextZoom = 100;
    private Core core;
    private final ExecutorService pool = Executors.newFixedThreadPool(4);

    /** A YouTube link another app shared with us, waiting for the page to pick it up. */
    private volatile String shared;

    private static final java.util.regex.Pattern YOUTUBE = java.util.regex.Pattern.compile(
            "https://(?:www\\.|m\\.|music\\.)?(?:youtube\\.com|youtu\\.be)/[^\\s\"'<>]+");

    /** Only YouTube links are accepted: any app can send us text. */
    private void takeShare(Intent i) {
        if (i == null || !Intent.ACTION_SEND.equals(i.getAction())) return;
        String text = i.getStringExtra(Intent.EXTRA_TEXT);
        java.util.regex.Matcher m = YOUTUBE.matcher(text == null ? "" : text);
        shared = m.find() ? m.group() : "";   // "" = something was shared that we cannot play
        i.setAction(Intent.ACTION_MAIN);      // handle it once
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        takeShare(i);
        web.evaluateJavascript("checkShare()", null);
    }

    /** A video was tapped in the YouTube screen: treat it like a shared link. */
    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK_VIDEO || result != RESULT_OK || data == null) return;
        shared = data.getStringExtra(YouTubeActivity.LINK);
        web.evaluateJavascript("checkShare()", null);
    }

    private static final int PICK_VIDEO = 2;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        core = Core.get(this);
        takeShare(getIntent());
        if (Build.VERSION.SDK_INT >= 27) {
            setShowWhenLocked(true);
            setTurnScreenOn(true);
        }
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        baseTextZoom = web.getSettings().getTextZoom();       // what the phone's own font size gives
        web.getSettings().setAllowFileAccess(false);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                return true; // the page never navigates anywhere else
            }
        });
        web.addJavascriptInterface(new Bridge(), "Native");
        FrameLayout frame = new FrameLayout(this);
        frame.setFitsSystemWindows(true); // keeps the page clear of the status and navigation bars
        frame.addView(web);
        setContentView(frame);
        web.loadUrl("file:///android_asset/index.html");
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
        pool.execute(() -> Reminders.scheduleAll(this));
        startLink();
    }

    private void startLink() {
        if (core.needsService()) {
            startForegroundService(new Intent(this, RobotService.class));
        }
    }

    @Override
    protected void onDestroy() {
        if (bleClient != null) bleClient.close();
        pool.shutdown();
        web.destroy();
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        web.evaluateJavascript("go('home')", null);
    }

    private void reply(String id, JSONObject result) {
        runOnUiThread(() -> web.evaluateJavascript("__reply(" + JSONObject.quote(id) + "," + result + ")", null));
    }

    private static JSONObject obj(Object... kv) {
        JSONObject o = new JSONObject();
        try {
            for (int i = 0; i + 1 < kv.length; i += 2) o.put((String) kv[i], kv[i + 1]);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        return o;
    }

    private final class Bridge {
        @JavascriptInterface
        public void call(String id, String method, String json) {
            pool.execute(() -> {
                try {
                    JSONObject result = handle(id, method, new JSONObject(json));
                    if (result != null) reply(id, result);
                } catch (Exception e) {
                    reply(id, obj("ok", false, "error", String.valueOf(e.getMessage())));
                }
            });
        }
    }

    private JSONObject handle(String id, String method, JSONObject a) throws Exception {
        switch (method) {
            case "data":
                return obj("ok", true, "data", core.data());
            case "save": {
                JSONObject d = core.data();
                JSONObject in = Sanitize.saved(a.getJSONObject("data"));
                for (java.util.Iterator<String> k = in.keys(); k.hasNext(); ) {
                    String key = k.next();
                    if (!"log".equals(key)) d.put(key, in.get(key));
                }
                core.save(d);
                core.applySettings();
                Reminders.scheduleAll(this);
                runOnUiThread(() -> startForegroundService(new Intent(this, RobotService.class)));
                return obj("ok", true);
            }
            case "status": {
                RobotClient.State s = core.robot.state();
                core.lastState = s;
                String key = Reminders.firstPending(core);
                Boolean hold;
                long until;
                synchronized (core.policy) {
                    core.policy.shouldBeAwake(System.currentTimeMillis(), Core.minuteOfDay());
                    hold = core.policy.hold;
                    until = core.policy.holdUntil;
                }
                return obj("ok", true, "state", s.name(),
                        "hold", hold == null ? JSONObject.NULL : hold,
                        "minutesLeft", hold == null || until == WakePolicy.FOREVER ? -1
                                : (until - System.currentTimeMillis() + 59999) / 60000,
                        "pending", key == null ? JSONObject.NULL : key);
            }
            case "wake":
            case "extend": {
                int minutes = a.optInt("minutes", 30);
                boolean ok = "wake".equals(method) ? core.wakeFor(minutes) : core.extend(minutes);
                runOnUiThread(this::startLink); // so that a timed awake period also ends
                return obj("ok", ok);
            }
            case "sleep":
                return obj("ok", core.sleepNow());
            case "say":
                return obj("ok", true, "robot", core.say(Sanitize.text(a.getString("text"), 300), a.optBoolean("wave"), false));
            case "textSize": {
                int zoom = baseTextZoom * Math.max(80, Math.min(180, a.optInt("percent", 100))) / 100;
                runOnUiThread(() -> web.getSettings().setTextZoom(zoom));
                return obj("ok", true);
            }
            case "quiet":
                core.voice.stop();
                return obj("ok", true);
            case "youtube":
                runOnUiThread(() -> startActivityForResult(new Intent(this, YouTubeActivity.class), PICK_VIDEO));
                return obj("ok", true);
            case "youtubeApp": // the real app, already signed in; a video comes back through Share
                open(new Intent(Intent.ACTION_VIEW, Uri.parse("https://www.youtube.com/"))
                        .setPackage("com.google.android.youtube"));
                return obj("ok", true);
            case "shared": {
                String link = shared;
                shared = null;
                return obj("ok", true, "link", link == null ? JSONObject.NULL : link);
            }
            case "music":
                return music(a.getString("path"), a.optJSONObject("body"));
            case "blePerm":
                return obj("ok", blePermission());
            case "bleScan":
                if (!ble().on()) return obj("ok", false, "error", "bluetooth_off");
                return obj("ok", true, "robots", ble().scan(8000));
            case "bleJoin": {
                String address = Sanitize.bleAddress(a.optString("address")), pin = Sanitize.pin(a.optString("pin"));
                if (address.isEmpty() || pin.isEmpty()) return obj("ok", false, "error", "bad_input");
                ble().connect(address);
                String r = ble().join(pin);
                if (!r.startsWith("OK")) ble().close();
                return obj("ok", r.startsWith("OK"), "reply", Sanitize.text(r, 120));
            }
            case "bleWifi": {
                JSONObject st = ble().wifiStatus();
                return obj("ok", true, "status", st, "networks", ble().wifiScan());
            }
            case "bleConnect": {
                String ssid = Sanitize.text(a.optString("ssid"), 32), pw = a.optString("password");
                if (ssid.isEmpty() || !Sanitize.secret(pw, 0, 63) || (!pw.isEmpty() && pw.length() < 8)) return obj("ok", false, "error", "bad_input");
                String r = ble().wifiConnect(ssid, pw);
                return obj("ok", r.startsWith("OK"), "reply", Sanitize.text(r, 120));
            }
            case "bleStatus":
                return obj("ok", true, "status", ble().wifiStatus());
            case "bleClose":
                ble().close();
                return obj("ok", true);
            case "voices": {
                if (a.has("engine")) core.chooseVoice(a.getString("engine"), "");
                JSONObject result = core.voice.choices(core.data().optString("ttsEngine"));
                return result.put("voice", core.data().optString("ttsVoice"));
            }
            case "preview": {
                core.chooseVoice(core.data().optString("ttsEngine"), a.getString("voice"));
                boolean ok = core.voice.speakOnPhone(
                        "Đến giờ rồi ạ. Ông bà nhớ uống thuốc, rồi mình trò chuyện nhé.");
                return obj("ok", ok);
            }
            case "voiceCheck":
                return obj("ok", core.voice.hasVietnamese());
            case "answer":
                Reminders.answer(this, a.getString("key"), a.getBoolean("done"));
                if (a.getBoolean("done")) core.say("Dạ, tốt lắm ạ.", false, false);
                return obj("ok", true);
            case "battery":
                open(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
                return obj("ok", true);
            default:
                return obj("ok", false, "error", "unknown method");
        }
    }

    /** Sends one request to the music service on the robot (port 8780) with the saved code. */
    private JSONObject music(String path, JSONObject body) throws Exception {
        if (!Sanitize.musicPath(path)) return obj("ok", false, "error", "bad_path");
        body = cleanBody(path, body);
        JSONObject r = musicOnce(path, body);
        // No code yet, or the robot has a new one: ask the robot for it (it only hands it out just after it starts).
        boolean refused = r.optJSONObject("reply") != null
                && "Wrong or missing code.".equals(r.optJSONObject("reply").optString("message"));
        if (("no_token".equals(r.optString("error")) || refused) && pair()) r = musicOnce(path, body);
        return r;
    }

    private Ble bleClient;

    private synchronized Ble ble() {
        if (bleClient == null) bleClient = new Ble(this);
        return bleClient;
    }
    private volatile java.util.concurrent.CountDownLatch permWait;
    private volatile boolean permGranted;

    /** Asks for the Bluetooth permission (once) and waits for the answer. */
    private boolean blePermission() throws Exception {
        String[] need = Build.VERSION.SDK_INT >= 31
                ? new String[]{Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT}
                : new String[]{Manifest.permission.ACCESS_FINE_LOCATION};
        boolean all = true;
        for (String p : need) all &= checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED;
        if (all) return true;
        permWait = new java.util.concurrent.CountDownLatch(1);
        permGranted = false;
        runOnUiThread(() -> requestPermissions(need, 7));
        permWait.await(60, java.util.concurrent.TimeUnit.SECONDS);
        return permGranted;
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        if (code != 7) return;
        boolean all = results.length > 0;
        for (int r : results) all &= r == PackageManager.PERMISSION_GRANTED;
        permGranted = all;
        java.util.concurrent.CountDownLatch w = permWait;
        if (w != null) w.countDown();
    }

    private String robotHostName() {
        String host = Sanitize.host(core.data().optString("robotHost"));
        return host.isEmpty() ? "reachy-mini.local" : host;
    }

    /** Text sent on to the robot, cleaned for the request it belongs to. Passwords are only checked, never changed. */
    private static JSONObject cleanBody(String path, JSONObject body) throws Exception {
        JSONObject b = body == null ? new JSONObject() : body;
        JSONObject out = new JSONObject();
        switch (path) {
            case "/play":
                out.put("query", Sanitize.text(b.optString("query"), 300)).put("source", b.optString("source", "radio"));
                if (b.has("episode")) out.put("episode", Math.max(0, Math.min(50, b.optInt("episode"))));
                return out;
            case "/volume":
                return out.put("level", Math.max(0, Math.min(100, b.optInt("level"))));
            case "/memory/set":
                return out.put("text", Sanitize.block(b.optString("text"), 3000));
            case "/telegram/token":                 // the bot's secret: passed on to the robot, never kept or logged here
                if (!Sanitize.secret(b.optString("token"), 0, 100)) throw new IllegalArgumentException("token");
                return out.put("token", b.optString("token").trim());
            case "/telegram/remove":
                return out.put("id", b.optLong("id"));
            case "/prompt/set":
                return out.put("text", Sanitize.block(b.optString("text"), 4000));
            case "/wifi/connect":
                if (!Sanitize.secret(b.optString("password"), 0, 63)) throw new IllegalArgumentException("password");
                return out.put("ssid", Sanitize.text(b.optString("ssid"), 32)).put("password", b.optString("password"));
            case "/settings/set":
                if (b.has("announce")) out.put("announce", b.optBoolean("announce"));
                if (b.has("wake")) out.put("wake", Sanitize.text(b.optString("wake"), 30));
                if (b.has("antenna_wake")) out.put("antenna_wake", b.optBoolean("antenna_wake"));
                for (String k : new String[]{"interrupt_wake", "interrupt_voice"}) if (b.has(k)) out.put(k, b.optBoolean(k));
                if (b.has("name")) out.put("name", Sanitize.text(b.optString("name"), 40));
                if (b.has("age")) out.put("age", Math.max(0, Math.min(120, b.optInt("age"))));
                JSONObject delays = b.optJSONObject("delays");     // numbers only; the robot keeps each in its range
                if (delays != null) {
                    JSONObject d = new JSONObject();
                    for (String k : new String[]{"end_silence", "follow_up", "interrupt", "action", "sleep", "antenna_settle", "face_away", "face_gap"}) {
                        double v = delays.optDouble(k);
                        if (!Double.isNaN(v) && !Double.isInfinite(v)) d.put(k, v);
                    }
                    out.put("delays", d);
                }
                return out;
            case "/admin/test":
                return out.put("name", Sanitize.text(b.optString("name"), 20));
            case "/admin/password":
                if (!Sanitize.secret(b.optString("current"), 1, 128) || !Sanitize.secret(b.optString("new"), 8, 64))
                    throw new IllegalArgumentException("password");
                return out.put("current", b.optString("current")).put("new", b.optString("new"));
            default:
                return out;
        }
    }

    private synchronized boolean pair() {
        java.net.HttpURLConnection c = null;
        try {
            c = (java.net.HttpURLConnection) new java.net.URL("http://" + robotHostName() + ":8780/pair").openConnection();
            c.setConnectTimeout(4000);
            c.setReadTimeout(8000);
            c.setRequestMethod("POST");
            c.setDoOutput(true);
            c.setFixedLengthStreamingMode(0);
            c.getOutputStream().close();
            if (c.getResponseCode() != 200) return false;
            java.io.BufferedReader in = new java.io.BufferedReader(new java.io.InputStreamReader(c.getInputStream(), "UTF-8"));
            String token = new JSONObject(in.readLine()).optString("token");
            if (token.isEmpty()) return false;
            JSONObject d = core.data();
            d.put("musicToken", token);
            core.save(d);
            return true;
        } catch (Exception e) {
            return false;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    private JSONObject musicOnce(String path, JSONObject body) throws Exception {
        JSONObject d = core.data();
        String host = robotHostName();
        String token = d.optString("musicToken").trim();
        if (token.isEmpty()) return obj("ok", false, "error", "no_token");
        java.net.HttpURLConnection c = (java.net.HttpURLConnection) new java.net.URL("http://" + host + ":8780" + path).openConnection();
        try {
            c.setConnectTimeout(4000);
            c.setReadTimeout(55000);                       // starting a stream can take a while
            c.setRequestProperty("X-Token", token);
            if (!"/status".equals(path)) {
                c.setRequestMethod("POST");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                byte[] bytes = (body == null ? new JSONObject() : body).toString().getBytes("UTF-8");
                c.setFixedLengthStreamingMode(bytes.length);
                try (java.io.OutputStream o = c.getOutputStream()) { o.write(bytes); }
            }
            int code = c.getResponseCode();
            java.io.InputStream in = code < 400 ? c.getInputStream() : c.getErrorStream();
            java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            for (int n; in != null && (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
            return obj("ok", true, "reply", new JSONObject(new String(out.toByteArray(), "UTF-8")));
        } catch (java.io.IOException e) {
            return obj("ok", false, "error", "unreachable");
        } finally {
            c.disconnect();
        }
    }

    private void open(Intent i) {
        runOnUiThread(() -> {
            try {
                startActivity(i);
            } catch (RuntimeException ignored) {
                // no app on this phone can handle it; the number is still shown on screen
            }
        });
    }
}
