import vn.deskmate.mini.WifiSeal;

import java.nio.charset.StandardCharsets;
import java.util.Base64;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** Checks the Bluetooth Wi-Fi sealing against the published curve test values and a robot-side decrypt. No phone needed. */
public class WifiSealTest {
    static int failed = 0;
    static void check(String n, boolean ok) { System.out.println((ok ? "PASS  " : "FAIL  ") + n); if (!ok) failed++; }
    static byte[] hex(String s) { byte[] b = new byte[s.length() / 2]; for (int i = 0; i < b.length; i++) b[i] = (byte) Integer.parseInt(s.substring(2 * i, 2 * i + 2), 16); return b; }
    static String hex(byte[] b) { StringBuilder s = new StringBuilder(); for (byte x : b) s.append(String.format("%02x", x)); return s.toString(); }

    public static void main(String[] a) throws Exception {
        // RFC 7748 section 5.2, first vector
        check("x25519 vector", hex(WifiSeal.x25519(hex("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4"),
                hex("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c"))).equals("c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552"));
        // RFC 7748 section 6.1 Diffie-Hellman
        byte[] ap = hex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"), bp = hex("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb");
        check("public key", hex(WifiSeal.publicKey(ap)).equals("8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"));
        check("shared secret", hex(WifiSeal.x25519(ap, WifiSeal.publicKey(bp))).equals("4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"));
        // RFC 5869 test case 1, first 32 bytes
        byte[] okm = WifiSeal.hkdf(hex("0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b"), hex("000102030405060708090a0b0c"), hex("f0f1f2f3f4f5f6f7f8f9"), 32);
        check("hkdf vector", hex(okm).equals("3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf"));

        // the robot's side of the exchange, as the daemon does it
        byte[] robotPriv = hex("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb"), phonePriv = hex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a");
        String pk = Base64.getEncoder().encodeToString(WifiSeal.publicKey(robotPriv));
        String text = WifiSeal.seal("Nhà \"Lan\"", "mat-khau-1234", "AB12C", pk, "kid1", phonePriv, new byte[12]);
        check("command word", text.startsWith("WIFI_CONNECT_ENC {"));
        String json = text.substring("WIFI_CONNECT_ENC ".length());
        String epk = field(json, "epk"), ct = field(json, "ct"), nonce = field(json, "nonce");
        byte[] shared = WifiSeal.x25519(robotPriv, Base64.getDecoder().decode(epk));
        byte[] key = WifiSeal.hkdf(shared, "AB12C".getBytes(StandardCharsets.UTF_8), "reachy-mini-wifi-psk-v1".getBytes(StandardCharsets.UTF_8), 32);
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, Base64.getDecoder().decode(nonce)));
        c.updateAAD("Nhà \"Lan\"".getBytes(StandardCharsets.UTF_8));
        check("robot opens it", new String(c.doFinal(Base64.getDecoder().decode(ct)), StandardCharsets.UTF_8).equals("mat-khau-1234"));
        check("password not in the text", !text.contains("mat-khau"));
        boolean wrong = false;
        try {
            byte[] bad = WifiSeal.hkdf(shared, "ZZZZZ".getBytes(StandardCharsets.UTF_8), "reachy-mini-wifi-psk-v1".getBytes(StandardCharsets.UTF_8), 32);
            Cipher d = Cipher.getInstance("AES/GCM/NoPadding");
            d.init(Cipher.DECRYPT_MODE, new SecretKeySpec(bad, "AES"), new GCMParameterSpec(128, Base64.getDecoder().decode(nonce)));
            d.updateAAD("Nhà \"Lan\"".getBytes(StandardCharsets.UTF_8));
            d.doFinal(Base64.getDecoder().decode(ct));
        } catch (Exception e) { wrong = true; }
        check("wrong PIN fails", wrong);
        System.out.println(failed == 0 ? "all passed" : failed + " FAILED");
        System.exit(failed == 0 ? 0 : 1);
    }
    static String field(String json, String k) { int i = json.indexOf("\"" + k + "\":\"") + k.length() + 4; return json.substring(i, json.indexOf('"', i)); }
}
