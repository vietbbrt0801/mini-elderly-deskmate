# Third-party components in the Android app

- **sherpa-onnx** 1.12.40 (k2-fsa), Apache-2.0: Java API sources in `src/com/k2fsa/sherpa/onnx/`
  (LibraryLoader.java replaced for Android) and `lib/arm64-v8a/libsherpa-onnx-jni.so`
  from the v1.12.40 `android-static-link-onnxruntime` release.
- **Piper voice vi_VN-vais1000-medium**, trained on the VAIS-1000 corpus, CC BY 4.0
  (https://creativecommons.org/licenses/by/4.0/). Attribution is shown in the app settings.
- **espeak-ng data** (assets/piper/espeak-ng-data): espeak-ng is GPL-3.0, and sherpa-onnx uses it for
  pronunciation. Check what this means for distributing the app before sharing it beyond testing.
