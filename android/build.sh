#!/bin/bash
# Builds Deskmate.apk with the Android SDK command-line tools only (no Gradle, nothing downloaded).
set -euo pipefail
cd "$(dirname "$0")"
SDK="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
BT="$SDK/build-tools/36.0.0"
JAR="$SDK/platforms/android-36/android.jar"
VERSION_CODE=1
VERSION_NAME=1.0

rm -rf build
mkdir -p build/gen build/classes build/dex dist

"$BT/aapt2" compile --dir res -o build/res.zip
"$BT/aapt2" link -o build/base.apk -I "$JAR" --manifest AndroidManifest.xml -A assets --java build/gen \
  --min-sdk-version 26 --target-sdk-version 35 \
  --version-code $VERSION_CODE --version-name $VERSION_NAME build/res.zip
javac -nowarn -source 17 -target 17 -encoding UTF-8 -classpath "$JAR" -d build/classes \
  $(find src build/gen -name '*.java')
"$BT/d8" --release --lib "$JAR" --min-api 26 --output build/dex $(find build/classes -name '*.class')
cp build/base.apk build/unaligned.apk
(cd build/dex && zip -q ../unaligned.apk classes.dex)
# Native library for 64-bit ARM phones (the app will not run on other phone types).
mkdir -p build/native && cp -R lib build/native/ && (cd build/native && zip -q -r ../unaligned.apk lib)
"$BT/zipalign" -f 4 build/unaligned.apk build/aligned.apk

# A local test signing key, created on first build. Not for publishing to a store.
# Keep it: Android only installs an update that is signed with the same key.
if [ ! -f debug.keystore ]; then
  keytool -genkeypair -keystore debug.keystore -storepass android -keypass android -alias deskmate \
    -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Deskmate Debug"
fi
"$BT/apksigner" sign --ks debug.keystore --ks-pass pass:android --ks-key-alias deskmate \
  --out dist/Deskmate.apk build/aligned.apk
"$BT/apksigner" verify dist/Deskmate.apk
echo "Built dist/Deskmate.apk"
