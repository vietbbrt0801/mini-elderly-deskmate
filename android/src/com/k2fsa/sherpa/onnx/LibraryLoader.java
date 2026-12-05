package com.k2fsa.sherpa.onnx;

/**
 * Deskmate's replacement for the library's own LibraryLoader, which is written for desktop Java.
 * On Android the native library is packaged in the app and loaded by name.
 */
public class LibraryLoader {
    private static boolean isLoaded = false;

    static synchronized void maybeLoad() {
        if (!isLoaded) {
            System.loadLibrary("sherpa-onnx-jni");
            isLoaded = true;
        }
    }

    public static void setAutoLoadEnabled(boolean enabled) {
        // always on
    }
}
