package vn.deskmate.mini;

import android.annotation.SuppressLint;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattDescriptor;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanFilter;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.Context;
import android.os.ParcelUuid;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

/**
 * Talks to the robot over Bluetooth Low Energy to find it and give it a Wi-Fi network, before it is on any network
 * (reachy_mini's "BLE WiFi provisioning"). One robot at a time. Calls block, so they run on the app's worker threads.
 * The robot's PIN (printed on the robot) is kept in memory only for the length of the session.
 */
@SuppressLint("MissingPermission") // the page asks for the permission first (MainActivity "blePerm")
final class Ble {
    static final UUID ADVERT = UUID.fromString("12345678-1234-5678-1234-56789abcdef3");
    static final UUID SERVICE = UUID.fromString("12345678-1234-5678-1234-56789abcdef0");
    static final UUID COMMAND = UUID.fromString("12345678-1234-5678-1234-56789abcdef1");
    static final UUID RESPONSE = UUID.fromString("12345678-1234-5678-1234-56789abcdef2");
    static final UUID CCCD = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb");

    private final Context context;
    private BluetoothGatt gatt;
    private BluetoothGattCharacteristic command, response;
    private volatile String read;
    private volatile int mtu = 23;
    private volatile String pin = "";
    private final LinkedBlockingQueue<String> notes = new LinkedBlockingQueue<>();
    private volatile CountDownLatch step = new CountDownLatch(1);
    private volatile boolean stepOk;

    Ble(Context c) { context = c.getApplicationContext(); }

    private BluetoothAdapter adapter() {
        BluetoothManager m = context.getSystemService(BluetoothManager.class);
        return m == null ? null : m.getAdapter();
    }

    boolean on() {
        BluetoothAdapter a = adapter();
        return a != null && a.isEnabled();
    }

    /** Robots in range, strongest first: [{"name","address","rssi"}]. */
    JSONArray scan(long ms) throws Exception {
        BluetoothAdapter a = adapter();
        if (a == null || !a.isEnabled()) throw new IllegalStateException("bluetooth_off");
        BluetoothLeScanner s = a.getBluetoothLeScanner();
        if (s == null) throw new IllegalStateException("bluetooth_off");
        Map<String, JSONObject> found = new LinkedHashMap<>();
        ScanCallback cb = new ScanCallback() {
            @Override public void onScanResult(int type, ScanResult r) {
                try {
                    String name = r.getDevice().getName();
                    if (name == null && r.getScanRecord() != null) name = r.getScanRecord().getDeviceName();
                    found.put(r.getDevice().getAddress(), new JSONObject().put("name", name == null ? "Reachy Mini" : name)
                            .put("address", r.getDevice().getAddress()).put("rssi", r.getRssi()));
                } catch (Exception ignored) { }
            }
        };
        ScanFilter filter = new ScanFilter.Builder().setServiceUuid(new ParcelUuid(ADVERT)).build();
        s.startScan(java.util.Collections.singletonList(filter),
                new ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), cb);
        try {
            Thread.sleep(ms);
        } finally {
            s.stopScan(cb);
        }
        List<JSONObject> list = new ArrayList<>(found.values());
        list.sort((x, y) -> y.optInt("rssi") - x.optInt("rssi"));
        JSONArray out = new JSONArray();
        for (JSONObject o : list) out.put(o);
        return out;
    }

    private final BluetoothGattCallback callback = new BluetoothGattCallback() {
        @Override public void onConnectionStateChange(BluetoothGatt g, int status, int state) {
            if (state == BluetoothProfile.STATE_CONNECTED && status == BluetoothGatt.GATT_SUCCESS) {
                if (!g.requestMtu(512)) g.discoverServices();
            } else {
                done(false);
            }
        }
        @Override public void onMtuChanged(BluetoothGatt g, int m, int status) {
            if (status == BluetoothGatt.GATT_SUCCESS) mtu = m;
            g.discoverServices();
        }
        @Override public void onServicesDiscovered(BluetoothGatt g, int status) {
            android.bluetooth.BluetoothGattService svc = g.getService(SERVICE);
            if (status != BluetoothGatt.GATT_SUCCESS || svc == null) { done(false); return; }
            command = svc.getCharacteristic(COMMAND);
            BluetoothGattCharacteristic resp = svc.getCharacteristic(RESPONSE);
            response = resp;
            if (command == null || resp == null) { done(false); return; }
            g.setCharacteristicNotification(resp, true);
            BluetoothGattDescriptor d = resp.getDescriptor(CCCD);
            if (d == null) { done(false); return; }
            d.setValue(BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE);
            if (!g.writeDescriptor(d)) done(false);
        }
        @Override public void onDescriptorWrite(BluetoothGatt g, BluetoothGattDescriptor d, int status) {
            done(status == BluetoothGatt.GATT_SUCCESS);
        }
        @Override public void onCharacteristicWrite(BluetoothGatt g, BluetoothGattCharacteristic c, int status) {
            done(status == BluetoothGatt.GATT_SUCCESS);
        }
        @Override public void onCharacteristicRead(BluetoothGatt g, BluetoothGattCharacteristic c, int status) {
            byte[] v = c.getValue();
            read = status == BluetoothGatt.GATT_SUCCESS && v != null ? text(v) : null;
            done(status == BluetoothGatt.GATT_SUCCESS);
        }
        @Override public void onCharacteristicChanged(BluetoothGatt g, BluetoothGattCharacteristic c) {
            byte[] v = c.getValue();
            if (v != null) notes.offer(text(v));
        }
    };

    private static String text(byte[] v) {
        return new String(v, java.nio.charset.StandardCharsets.UTF_8).trim();
    }

    private void done(boolean ok) {
        stepOk = ok;
        step.countDown();
    }

    private boolean await(long ms) throws InterruptedException {
        return step.await(ms, TimeUnit.MILLISECONDS) && stepOk;
    }

    /** Connects to one robot found by scan(). */
    synchronized void connect(String address) throws Exception {
        close();
        BluetoothAdapter a = adapter();
        if (a == null || !a.isEnabled()) throw new IllegalStateException("bluetooth_off");
        BluetoothDevice d = a.getRemoteDevice(address);
        step = new CountDownLatch(1);
        stepOk = false;
        notes.clear();
        gatt = d.connectGatt(context, false, callback, BluetoothDevice.TRANSPORT_LE);
        if (!await(15000)) {
            close();
            throw new IllegalStateException("not_connected");
        }
    }

    /**
     * One command in, the robot's answer out. The robot answers quick commands (PIN_...) by only changing the reply
     * value, with no notification, so the value is read after every write; slow ones answer "OK: working" there and
     * send the real answer later as a notification.
     */
    synchronized String send(String text, long timeoutMs) throws Exception {
        // only the command's name and whether it worked are logged: never the PIN, the password or network names
        String name = text.startsWith("PIN_") ? "PIN" : text.split(" ")[0];
        try {
            String r = exchange(text, timeoutMs);
            android.util.Log.i("DeskmateBle", name + " -> " + (r.startsWith("ERROR") ? r : "answered, " + r.length() + " chars"));
            return r;
        } catch (Exception e) {
            android.util.Log.i("DeskmateBle", name + " -> failed: " + e.getMessage());
            throw e;
        }
    }

    private String exchange(String text, long timeoutMs) throws Exception {
        if (gatt == null || command == null) throw new IllegalStateException("not_connected");
        byte[] bytes = text.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        if (bytes.length > 509) throw new IllegalStateException("too_long");
        notes.clear();
        step = new CountDownLatch(1);
        stepOk = false;
        command.setWriteType(BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT);
        command.setValue(bytes);
        if (!gatt.writeCharacteristic(command) || !await(8000)) throw new IllegalStateException("write_failed");
        step = new CountDownLatch(1);
        stepOk = false;
        read = null;
        if (response != null && gatt.readCharacteristic(response) && await(8000)) {
            String now = read;
            if (now != null && !now.isEmpty() && !now.equalsIgnoreCase("OK: working")) return now;
        }
        long end = System.currentTimeMillis() + timeoutMs;
        while (true) {
            String n = notes.poll(Math.max(1, end - System.currentTimeMillis()), TimeUnit.MILLISECONDS);
            if (n == null) throw new IllegalStateException("timeout");
            if (!n.equalsIgnoreCase("OK: working")) return n;
        }
    }

    /** Opens the robot's short session with the PIN printed on it. */
    String join(String code) throws Exception {
        String r = send("PIN_" + code, 8000);
        if (r.startsWith("OK")) pin = code;
        return r;
    }

    JSONObject wifiStatus() throws Exception {
        return new JSONObject(send("WIFI_STATUS", 15000));
    }

    JSONArray wifiScan() throws Exception {
        String r = send("WIFI_SCAN", 30000);
        if (r.startsWith("ERROR")) throw new IllegalStateException(r);
        return new JSONArray(r);
    }

    /** Seals the password with the robot's one-off key and the PIN, and asks the robot to join. Returns its answer. */
    String wifiConnect(String ssid, String password) throws Exception {
        if (pin.isEmpty()) throw new IllegalStateException("no_pin");
        JSONObject key = new JSONObject(send("WIFI_KEYEX", 15000));
        String text = WifiSeal.seal(ssid, password, pin, key.getString("pk"), key.getString("kid"));
        return send(text, 20000);
    }

    synchronized void close() {
        BluetoothGatt g = gatt;
        gatt = null;
        command = null;
        response = null;
        pin = "";
        if (g != null) {
            try { g.disconnect(); g.close(); } catch (Exception ignored) { }
        }
    }
}
