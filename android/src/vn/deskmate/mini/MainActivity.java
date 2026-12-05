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
                JSONObject in = a.getJSONObject("data");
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
                return obj("ok", true, "robot", core.say(a.getString("text"), a.optBoolean("wave"), false));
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
        JSONObject r = musicOnce(path, body);
        // No code yet, or the robot has a new one: ask the robot for it (it only hands it out just after it starts).
        boolean refused = r.optJSONObject("reply") != null
                && "Wrong or missing code.".equals(r.optJSONObject("reply").optString("message"));
        if (("no_token".equals(r.optString("error")) || refused) && pair()) r = musicOnce(path, body);
        return r;
    }

    private String robotHostName() {
        String host = core.data().optString("robotHost").trim().replaceFirst("^https?://", "").replaceAll("[:/].*$", "");
        return host.isEmpty() ? "reachy-mini.local" : host;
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
