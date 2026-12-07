# Deskmate (Android)

Phone app for the Mini Elderly Deskmate. The phone keeps the alarms; the robot does the alarming.

Build: `bash build.sh` (output `dist/Deskmate.apk`). Needs a JDK and Android SDK platform 36 and
build-tools 36.0.0. Keep `debug.keystore`: updates must be signed with the same key.

## Wake, sleep and connection (read from reachy_mini 1.15.0, the version on the Mac)
- No general inactivity sleep timer was found. The daemon returns the robot to sleep 1.5 s (15 s for a
  handoff) after a remote session lets go, and has related reset paths when a robot app ends.
- The app uses plain HTTP, which does not take the robot's app slot.
- "Sleep" uses `/move/play/goto_sleep`: sleep pose, motors off, daemon and HTTP stay up. The app
  never calls `/daemon/stop` and cannot reconnect to a powered-off robot.
- "Wake" enables the motors, then plays wake-up. `wake_up` alone does not enable them.
- The app checks every 10 s. During an awake period (button or schedule) it wakes the robot again
  if it went to sleep or restarted, unless another app on the robot is using it. During that period
  this also overrides someone putting the robot to sleep by other means; use the app's sleep button.

## First setup on the phone
1. Install the APK (allow installing from this source), open it, allow notifications.
2. First run: the first screen sets the robot's Wi-Fi (also in Settings). Put phone and robot on the same Wi-Fi. If `reachy-mini.local` is not found, enter the robot's IP in Settings > Nâng cao.
3. Install a Vietnamese voice in the phone's text-to-speech settings. Use "thử giọng nói trên robot".
4. In the battery settings, set Deskmate to unrestricted. Keep the phone charging.
5. Add reminders, then test one a few minutes ahead with the screen off.

## Tested
- `test/SimTest.java` (robot client and wake policy) passed against the mockup simulator, including
  180 s asleep with the connection up.
- Screens checked in a computer browser with a stand-in for the phone.
- The APK builds and its signature verifies.

## Bluetooth setup (first run, and Settings > "Nối Wi-Fi cho robot qua Bluetooth")
`Ble.java` scans for the robot's Bluetooth advert, connects, opens the robot's session with the code printed on it, lists
Wi-Fi networks and sends the chosen one; `WifiSeal.java` encrypts the Wi-Fi password the way the robot expects
(`reachy_mini` BLE_WIFI_PROVISIONING.md). `android/test/WifiSealTest.java` checks the maths against published test values.
Not yet tried against a real robot. The robot's authors note this scheme does not stop someone in Bluetooth range who
impersonates the robot during setup.

## Input cleaning
`Sanitize.java` cleans everything the page saves or sends (hidden characters, lengths, host name shape, time format, a list of
allowed robot paths); `android/test/SanitizeTest.java` checks it without a phone. The page cleans the same things first.

## Not tested
Most things on an Android device: alarms, background service, boot restore, Telegram, the voice picker. Anything on the real robot: audible playback, waking after power-on, restarting a
stopped backend (the mockup simulator cannot do it), Wi-Fi staying up over many hours.

## Where input goes
By design, the phone takes no voice or camera input. It has no microphone or camera permission.
The only input here is typing on the screen: medicine reminders, robot address and
schedule. Starting and holding a conversation, listening, a wake word and the camera belong on the
robot (not built yet). The phone only sends output: reminder speech to the robot. Telegram messages to relatives were removed.

Until the robot can hear answers, "Đã làm rồi" / "Chưa" on a reminder are still tapped on the phone.

## Limits
- If the phone is off, dead or away from home, there are no reminders.
- Not an emergency or medical device. "Done" answers are self-reported.
- The robot API has no password: anyone on the same Wi-Fi can control the robot.
- **Tìm trên YouTube** (music screen) shows YouTube's mobile site inside the app (`YouTubeActivity`); tapping a video sends its link to the robot. Google does not allow sign-in there; **Mở ứng dụng YouTube** opens the signed-in YouTube app, and Share sends the video back. Medicine reminders are edited on the **Nhắc thuốc** screen. Search and picking were tried on a phone; playback on the robot was not.
- The app pairs with the robot's music service by itself: within 10 minutes of the service starting, one phone can fetch the code.
- 64-bit ARM phones only (the speech library is built for that).

## Saving settings

There are no save buttons. A switch or time is saved the moment it changes; typed text is saved after a short pause or on leaving the screen (the robot address when the field is left). Deleting a reminder takes two taps. Wi-Fi connect and the SSH password change are actions and keep their own buttons.

When the robot cannot be found, the home screen is covered by one screen with the Bluetooth and Wi-Fi setup. It closes by itself when the robot is back, or with its button.
