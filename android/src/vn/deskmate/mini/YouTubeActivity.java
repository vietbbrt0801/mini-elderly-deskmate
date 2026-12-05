package vn.deskmate.mini;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.Toast;

/**
 * YouTube's own mobile site inside the app, to search and look through videos. Tapping a video does not play it here:
 * its link goes back to MainActivity, which asks the robot to play it. No API key and no link copying.
 */
public class YouTubeActivity extends Activity {
    static final String LINK = "link";
    private WebView web;
    private boolean picked;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        Button back = new Button(this);
        back.setText("⬅ Quay lại");
        back.setTextSize(22);
        back.setAllCaps(false);
        back.setOnClickListener(v -> finish());

        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setMediaPlaybackRequiresUserGesture(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                // Google refuses sign-in inside another app's web view, so say what to do instead.
                if ("accounts.google.com".equals(u.getHost())) {
                    Toast.makeText(YouTubeActivity.this,
                            "Không đăng nhập được ở đây. Hãy dùng nút “Mở ứng dụng YouTube”.", Toast.LENGTH_LONG).show();
                    return true;
                }
                return take(u) || !allowed(u);
            }

            // The site changes pages without loading them, so a tapped video only shows up here.
            @Override
            public void doUpdateVisitedHistory(WebView v, String url, boolean reload) {
                take(Uri.parse(url));
            }
        });

        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setFitsSystemWindows(true);
        box.addView(back, new LinearLayout.LayoutParams(-1, -2));
        box.addView(web, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(box);
        web.loadUrl("https://m.youtube.com/");
    }

    /** Stay on YouTube (and its consent page, which the person answers). */
    private static boolean allowed(Uri u) {
        String h = u.getHost();
        return "https".equals(u.getScheme()) && h != null
                && (h.equals("m.youtube.com") || h.equals("www.youtube.com") || h.equals("youtube.com")
                || h.equals("consent.youtube.com") || h.equals("consent.google.com"));
    }

    /** If this address is a video, hand it back and close. */
    private boolean take(Uri u) {
        if (picked || !allowed(u) || u.getPath() == null) return picked;
        String id = null;
        if (u.getPath().equals("/watch")) id = u.getQueryParameter("v");
        else if (u.getPath().startsWith("/shorts/")) id = u.getLastPathSegment();
        if (id == null || !id.matches("[A-Za-z0-9_-]{11}")) return false;
        picked = true;
        web.stopLoading();
        web.onPause();
        setResult(RESULT_OK, new Intent().putExtra(LINK, "https://www.youtube.com/watch?v=" + id));
        finish();
        return true;
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else finish();
    }

    @Override
    protected void onDestroy() {
        web.destroy();
        super.onDestroy();
    }
}
