package vn.deskmate.mini;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Restores alarms and the robot connection after a phone restart, app update or clock change. */
public class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        String a = String.valueOf(i.getAction());
        if (!a.equals(Intent.ACTION_BOOT_COMPLETED) && !a.equals(Intent.ACTION_MY_PACKAGE_REPLACED)
                && !a.equals(Intent.ACTION_TIME_CHANGED) && !a.equals(Intent.ACTION_TIMEZONE_CHANGED)) return;
        Reminders.scheduleAll(c);
        Reminders.restorePending(c);
        if (Core.get(c).data().optBoolean("keepConnection")) {
            c.startForegroundService(new Intent(c, RobotService.class));
        }
    }
}
