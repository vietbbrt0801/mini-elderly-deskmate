package vn.deskmate.mini;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Foreground service that keeps the link to the robot: checks it every 10 seconds, reconnects on
 * its own, applies the wake schedule, and delivers reminders.
 */
public class RobotService extends Service {
    static final String REMINDER = "vn.deskmate.mini.REMINDER";
    private static final int ONGOING = 1;
    static final int ALERT = 2;

    private final ScheduledExecutorService poller = Executors.newSingleThreadScheduledExecutor();
    private final ScheduledExecutorService worker = Executors.newSingleThreadScheduledExecutor();
    private final AtomicInteger busy = new AtomicInteger();
    private ScheduledFuture<?> loop;
    private PowerManager.WakeLock cpu;
    private WifiManager.WifiLock wifi;
    private String shown = "";

    @Override
    public void onCreate() {
        super.onCreate();
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel("link", "Kết nối robot", NotificationManager.IMPORTANCE_LOW));
        NotificationChannel alert = new NotificationChannel("alert", "Lời nhắc", NotificationManager.IMPORTANCE_HIGH);
        alert.setSound(null, null); // the robot or the app does the talking
        alert.enableVibration(true);
        nm.createNotificationChannel(alert);
        cpu = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "deskmate:link");
        cpu.setReferenceCounted(false);
        wifi = getApplicationContext().getSystemService(WifiManager.class)
                .createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "deskmate:link");
        wifi.setReferenceCounted(false);
    }

    private Notification ongoing(String text) {
        PendingIntent open = PendingIntent.getActivity(this, 2, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, "link")
                .setSmallIcon(R.drawable.ic_stat)
                .setContentTitle("Deskmate")
                .setContentText(text)
                .setContentIntent(open)
                .setOngoing(true)
                .build();
    }

    @Override
    public int onStartCommand(Intent i, int flags, int startId) {
        String text = "Đang giữ kết nối với robot";
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(ONGOING, ongoing(text), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE);
        } else {
            startForeground(ONGOING, ongoing(text));
        }
        Core core = Core.get(this);
        boolean keep = core.needsService();
        if (keep) startLoop();
        if (i != null && REMINDER.equals(i.getAction())) {
            String kind = i.getStringExtra("kind");
            String key = i.getStringExtra("key");
            busy.incrementAndGet();
            cpu.acquire();
            worker.execute(() -> {
                try {
                    if ("daily".equals(kind) || Reminders.pending(core).has(key)) notifyReminder(key);
                    Reminders.deliver(this, kind, key);
                    if (!Reminders.pending(core).has(key)) cancelAlert();
                } finally {
                    busy.decrementAndGet();
                    if (core.needsService()) startLoop(); // a reminder starts a timed awake period
                    // Leave a short time for phone speech to finish before letting go.
                    worker.schedule(this::stopIfIdle, 20, TimeUnit.SECONDS);
                }
            });
        } else if (!keep) {
            stopIfIdle();
        }
        return keep ? START_STICKY : START_NOT_STICKY;
    }

    private synchronized void startLoop() {
        // Without these the phone may doze and stop checking the robot. Costs battery.
        cpu.acquire();
        wifi.acquire();
        if (loop == null) loop = poller.scheduleWithFixedDelay(this::poll, 0, 10, TimeUnit.SECONDS);
    }

    private void notifyReminder(String key) {
        PendingIntent open = PendingIntent.getActivity(this, 3,
                new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                PendingIntent.FLAG_IMMUTABLE);
        getSystemService(NotificationManager.class).notify(ALERT, new Notification.Builder(this, "alert")
                .setSmallIcon(R.drawable.ic_stat)
                .setContentTitle("⏰ Đến giờ rồi")
                .setContentText(key.substring(key.indexOf('|') + 1))
                .setCategory(Notification.CATEGORY_ALARM)
                .setContentIntent(open)
                .setFullScreenIntent(open, true)
                .setAutoCancel(true)
                .build());
    }

    private void cancelAlert() {
        getSystemService(NotificationManager.class).cancel(ALERT);
    }

    private void poll() {
        try {
            Core core = Core.get(this);
            core.tick();
            String text;
            switch (core.lastState) {
                case AWAKE: text = "Robot đang thức"; break;
                case ASLEEP: text = "Robot đang ngủ, vẫn kết nối"; break;
                case STOPPED: text = "Đã thấy robot, phần điều khiển đang tắt"; break;
                default: text = "Chưa tìm thấy robot, đang thử lại";
            }
            if (!text.equals(shown)) {
                shown = text;
                getSystemService(NotificationManager.class).notify(ONGOING, ongoing(text));
            }
            if (!core.needsService()) worker.schedule(this::stopIfIdle, 1, TimeUnit.SECONDS);
        } catch (RuntimeException ignored) {
            // never let one bad check stop the loop
        }
    }

    private void stopIfIdle() {
        if (busy.get() == 0 && !Core.get(this).needsService()) {
            cpu.release();
            stopForeground(true);
            stopSelf();
        }
    }

    @Override
    public void onDestroy() {
        poller.shutdownNow();
        worker.shutdownNow();
        cpu.release();
        wifi.release();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }
}
