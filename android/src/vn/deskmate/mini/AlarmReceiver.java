package vn.deskmate.mini;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public class AlarmReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        c.startForegroundService(new Intent(c, RobotService.class)
                .setAction(RobotService.REMINDER)
                .putExtra("kind", i.getStringExtra("kind"))
                .putExtra("key", i.getStringExtra("key")));
    }
}
