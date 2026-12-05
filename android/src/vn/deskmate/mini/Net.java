package vn.deskmate.mini;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** The only code that sends anything outside the home network: Telegram messages to relatives. */
final class Net {
    private Net() { }

    /** Messages every relative that has a Telegram chat id. Returns how many were accepted by Telegram. */
    static int telegram(Core core, String text) {
        JSONObject d = core.data();
        String token = d.optString("telegramToken").trim();
        JSONArray rel = d.optJSONArray("relatives");
        if (token.isEmpty() || rel == null) return 0;
        int sent = 0;
        for (int i = 0; i < rel.length(); i++) {
            String chat = rel.optJSONObject(i).optString("chat").trim();
            if (chat.isEmpty()) continue;
            try {
                HttpURLConnection c = (HttpURLConnection) new URL("https://api.telegram.org/bot" + token + "/sendMessage").openConnection();
                c.setConnectTimeout(8000);
                c.setReadTimeout(30000);
                c.setRequestMethod("POST");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
                String form = "chat_id=" + URLEncoder.encode(chat, "UTF-8") + "&text=" + URLEncoder.encode(text, "UTF-8");
                try (OutputStream o = c.getOutputStream()) {
                    o.write(form.getBytes(StandardCharsets.UTF_8));
                }
                if (c.getResponseCode() < 400) {
                    try (InputStream in = c.getInputStream()) {
                        java.io.ByteArrayOutputStream body = new java.io.ByteArrayOutputStream();
                        byte[] buf = new byte[2048];
                        for (int n; (n = in.read(buf)) > 0; ) body.write(buf, 0, n);
                        if (new JSONObject(new String(body.toByteArray(), StandardCharsets.UTF_8)).optBoolean("ok")) sent++;
                    }
                }
                c.disconnect();
            } catch (Exception ignored) {
                // counted as not sent
            }
        }
        return sent;
    }

    static String now() {
        return new SimpleDateFormat("HH:mm dd/MM", Locale.US).format(new Date());
    }
}
