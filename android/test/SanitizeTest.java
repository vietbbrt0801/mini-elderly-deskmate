import vn.deskmate.mini.Sanitize;

/** Checks the string cleaning (no Android needed). Run: see android/README.md */
public class SanitizeTest {
    static int failed = 0;
    static void check(String name, boolean ok) { System.out.println((ok ? "PASS  " : "FAIL  ") + name); if (!ok) failed++; }
    public static void main(String[] a) {
        check("one line", Sanitize.text("  VOV3 \u0000\u0007 hay\n\n nhất‮ ", 50).equals("VOV3 hay nhất"));
        check("null", Sanitize.text(null, 5).equals(""));
        check("cut by characters", Sanitize.text("ab😀cd", 3).equals("ab😀"));
        check("block keeps lines", Sanitize.block("a \r\nb\u0000\n\nc", 50).equals("a\nb\n\nc"));
        check("host plain", Sanitize.host("reachy-mini.local").equals("reachy-mini.local"));
        check("host ip, scheme, port", Sanitize.host(" http://192.168.1.57:8780/x ").equals("192.168.1.57"));
        check("host with credentials rejected", Sanitize.host("evil.com@10.0.0.1").isEmpty());
        check("host with space rejected", Sanitize.host("a b").isEmpty());
        check("host with path trick", Sanitize.host("good.com/../x").equals("good.com"));
        check("host empty", Sanitize.host("").isEmpty() && Sanitize.host(null).isEmpty());
        check("host leading dash", Sanitize.host("-bad").isEmpty());
        check("time ok", Sanitize.time("06:30").equals("06:30") && Sanitize.time("24:00").isEmpty() && Sanitize.time("6:30").isEmpty());
        check("secret ok", Sanitize.secret("mật khẩu 123", 8, 63));
        check("secret control char", !Sanitize.secret("abc\u0000defgh", 8, 63));
        check("secret length", !Sanitize.secret("short", 8, 63) && !Sanitize.secret(new String(new char[70]).replace('\0', 'x'), 8, 63));
        check("paths", Sanitize.musicPath("/status") && Sanitize.musicPath("/admin/test") && !Sanitize.musicPath("/etc/passwd") && !Sanitize.musicPath(null));
        check("ble address", Sanitize.bleAddress("aa:bb:cc:dd:ee:ff").equals("AA:BB:CC:DD:EE:FF") && Sanitize.bleAddress("aa:bb").isEmpty() && Sanitize.bleAddress("x; rm").isEmpty());
        check("pin", Sanitize.pin(" AB12C ").equals("AB12C") && Sanitize.pin("AB 12").isEmpty() && Sanitize.pin("abc").isEmpty() && Sanitize.pin("123456789").isEmpty());
        System.out.println(failed == 0 ? "all passed" : failed + " FAILED");
        System.exit(failed == 0 ? 0 : 1);
    }
}
