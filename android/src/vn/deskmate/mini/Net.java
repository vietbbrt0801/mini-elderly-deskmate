package vn.deskmate.mini;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** Small helpers. The app sends nothing outside the home network. */
final class Net {
    private Net() { }

    static String now() {
        return new SimpleDateFormat("HH:mm dd/MM", Locale.US).format(new Date());
    }
}
