package vn.deskmate.mini;

import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Base64;

import javax.crypto.Cipher;
import javax.crypto.Mac;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * Seals a Wi-Fi password for the robot's Bluetooth command "WIFI_CONNECT_ENC" (scheme x25519-hkdf-sha256-aesgcm, as written in
 * reachy_mini's BLE_WIFI_PROVISIONING.md): ECDH with the robot's one-off key, HKDF-SHA256 (salt = the robot's PIN,
 * info = "reachy-mini-wifi-psk-v1"), AES-256-GCM with the network name as associated data.
 * The curve is done here (RFC 7748) because the phone's own X25519 support differs between Android versions.
 * Known limit, stated by the robot's authors: it protects against someone listening, not against someone in Bluetooth range
 * who answers in the robot's place during setup.
 */
public final class WifiSeal {
    private WifiSeal() { }

    private static final BigInteger P = BigInteger.ONE.shiftLeft(255).subtract(BigInteger.valueOf(19));
    private static final BigInteger A24 = BigInteger.valueOf(121665);

    private static BigInteger decode(byte[] b, boolean maskTop) {
        byte[] r = new byte[32];
        for (int i = 0; i < 32; i++) r[i] = b[31 - i];            // little endian -> big endian
        if (maskTop) r[0] &= 0x7f;
        return new BigInteger(1, r);
    }

    private static byte[] encode(BigInteger v) {
        byte[] be = v.mod(P).toByteArray(), out = new byte[32];
        for (int i = 0; i < be.length && i < 33; i++) {
            int j = be.length - 1 - i;
            if (i < 32) out[i] = be[j];
        }
        return out;
    }

    /** RFC 7748 X25519(k, u). Not constant-time: for one-off keys only. */
    public static byte[] x25519(byte[] k, byte[] u) {
        byte[] kc = k.clone();
        kc[0] &= (byte) 248;
        kc[31] &= 127;
        kc[31] |= 64;
        BigInteger scalar = decode(kc, false), x1 = decode(u, true).mod(P);
        BigInteger x2 = BigInteger.ONE, z2 = BigInteger.ZERO, x3 = x1, z3 = BigInteger.ONE;
        int swap = 0;
        for (int t = 254; t >= 0; t--) {
            int kt = scalar.testBit(t) ? 1 : 0;
            swap ^= kt;
            if (swap == 1) { BigInteger a = x2; x2 = x3; x3 = a; a = z2; z2 = z3; z3 = a; }
            swap = kt;
            BigInteger A = x2.add(z2).mod(P), AA = A.multiply(A).mod(P);
            BigInteger B = x2.subtract(z2).mod(P), BB = B.multiply(B).mod(P);
            BigInteger E = AA.subtract(BB).mod(P);
            BigInteger C = x3.add(z3).mod(P), D = x3.subtract(z3).mod(P);
            BigInteger DA = D.multiply(A).mod(P), CB = C.multiply(B).mod(P);
            x3 = DA.add(CB).mod(P).pow(2).mod(P);
            z3 = x1.multiply(DA.subtract(CB).mod(P).pow(2).mod(P)).mod(P);
            x2 = AA.multiply(BB).mod(P);
            z2 = E.multiply(AA.add(A24.multiply(E)).mod(P)).mod(P);
        }
        if (swap == 1) { BigInteger a = x2; x2 = x3; x3 = a; a = z2; z2 = z3; z3 = a; }
        return encode(x2.multiply(z2.modPow(P.subtract(BigInteger.valueOf(2)), P)).mod(P));
    }

    public static byte[] publicKey(byte[] priv) {
        byte[] nine = new byte[32];
        nine[0] = 9;
        return x25519(priv, nine);
    }

    private static byte[] hmac(byte[] key, byte[] data) throws Exception {
        Mac m = Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(key.length == 0 ? new byte[32] : key, "HmacSHA256"));
        return m.doFinal(data);
    }

    /** HKDF-SHA256 (RFC 5869), output of at most 32 bytes. */
    public static byte[] hkdf(byte[] secret, byte[] salt, byte[] info, int length) throws Exception {
        byte[] prk = hmac(salt, secret);
        byte[] in = new byte[info.length + 1];
        System.arraycopy(info, 0, in, 0, info.length);
        in[info.length] = 1;
        byte[] okm = hmac(prk, in);
        return java.util.Arrays.copyOf(okm, length);
    }

    /** The text to write to the robot: "WIFI_CONNECT_ENC {json}". robotPkB64 and kid come from its WIFI_KEYEX reply. */
    public static String seal(String ssid, String psk, String pin, String robotPkB64, String kid,
                              byte[] myPriv, byte[] nonce) throws Exception {
        byte[] shared = x25519(myPriv, Base64.getDecoder().decode(robotPkB64));
        byte[] key = hkdf(shared, pin.getBytes(StandardCharsets.UTF_8),
                "reachy-mini-wifi-psk-v1".getBytes(StandardCharsets.UTF_8), 32);
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, nonce));
        c.updateAAD(ssid.getBytes(StandardCharsets.UTF_8));
        byte[] ct = c.doFinal(psk.getBytes(StandardCharsets.UTF_8));          // ciphertext followed by the 16-byte tag
        Base64.Encoder b = Base64.getEncoder();
        return "WIFI_CONNECT_ENC {\"ssid\":" + quote(ssid) + ",\"kid\":" + quote(kid) + ",\"epk\":\"" + b.encodeToString(publicKey(myPriv))
                + "\",\"nonce\":\"" + b.encodeToString(nonce) + "\",\"ct\":\"" + b.encodeToString(ct) + "\"}";
    }

    public static String seal(String ssid, String psk, String pin, String robotPkB64, String kid) throws Exception {
        SecureRandom r = new SecureRandom();
        byte[] priv = new byte[32], nonce = new byte[12];
        r.nextBytes(priv);
        r.nextBytes(nonce);
        return seal(ssid, psk, pin, robotPkB64, kid, priv, nonce);
    }

    private static String quote(String s) {
        StringBuilder o = new StringBuilder("\"");
        for (char ch : s.toCharArray()) {
            if (ch == '"' || ch == '\\') o.append('\\').append(ch);
            else if (ch < 0x20) o.append(String.format("\\u%04x", (int) ch));
            else o.append(ch);
        }
        return o.append('"').toString();
    }
}
