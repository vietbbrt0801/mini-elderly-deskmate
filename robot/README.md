# Robot voice loop (work in progress)

A hands-free Vietnamese companion for elderly people on a Reachy Mini. Everything the person says goes in through the robot;
the phone app is only for medicine reminders, settings and music. For now the loop runs on a Mac, not on the robot.
State as of 5 December 2026.

## Run it

On the real robot (Mac on the robot's network, ssh key set up for `pollen@reachy-mini.local`):

```bash
env_reachy/bin/python robot/voice_loop.py --greet
```

In the simulator (this Mac's microphone and speakers). Start the daemon in one terminal, the loop in another:

```bash
env_reachy/bin/mjpython -m reachy_mini.daemon.app.main --sim --scene minimal
```

```bash
env_reachy/bin/python robot/voice_loop.py --sim --greet
```

The simulator needs `reachy-mini[mujoco]` in `env_reachy`. Its log shows a video streaming error; movement and the API still work.

| Option | Meaning |
|---|---|
| `--sim` | daemon on localhost, Mac microphone and speakers (`mac_audio.py`) |
| `--greet [TEXT]` | open a conversation at start; without TEXT the model writes the greeting |
| `--debug-heard` | print what is heard (or the wake score) while waiting for the wake phrase |
| `--no-live` | do not use Gemini: replies by `LLM_BACKEND` and the local Piper voice |
| `--no-llm` | repeat what was heard |
| `--control-port N` | local trigger port, default 8790, 0 = off |

### The robot speaks first (`triggers.py`)

- Once when the loop starts (`--no-greet` to turn off).
- At 08:00 and 19:00 (`CHECKIN_TIMES`).
- When it sees a face after 5 minutes without one, at most once an hour. **The camera is on while waiting**
  (`FACE_GREET`); only "face or no face" is read.
- When "Nói chuyện với robot" is tapped in the phone app (needs the music service running on the robot).

Set times and faces are silent from 21:00 to 07:00 (`QUIET_HOURS`). `--no-triggers` turns off all but the first.

Make the robot start a conversation at any time:

```bash
curl -X POST localhost:8790/initiate -d '{}'
```

With `{"text": "..."}` the line is read exactly, by the Piper voice (for reminders).

## What happens in a conversation

1. The wake phrase, said on its own: **xin chào** (`WAKE_WORD` in `config.py`). It is an everyday greeting, so it can wake
   the robot when people greet each other (`WAKE_ALLOW_COMMON`).
2. It says hello (`HELLO`) and starts a new conversation. If it cuts into music, it only pauses the music and listens,
   carrying on the earlier chat. One antenna is raised and held still while the robot listens, and the head
   does not follow faces; 1.5 s of quiet ends the request (at least 1.0 s in the app, 2.2 s after words that break off, like "nhắc bác ...").
3. The request's audio goes to Gemini Live, which answers in speech. The microphone is ignored while the robot talks.
4. Follow-ups need no wake phrase. 8 s of quiet, or "tạm biệt", ends the conversation.

If Gemini fails or there is no key, the recognized words go to Claude (`claude -p`) and Piper speaks the reply.

## Replies: Gemini Live (`gemini_live.py`)

- Model `gemini-3.8-live`, voice `Kore` (`LIVE_MODEL`, `LIVE_VOICE`; `LIVE = False` turns it off).
- Key: `GEMINI_API_KEY` in `.env` at the project root. It is read at start and never printed.
- Price on Google's page when checked: audio $3 per million tokens in, $12 out (25 tokens per second); text $0.50 in, $2 out.
- One session per conversation, so the model remembers earlier turns.
- Tried live: spoken greetings in the simulator. **Not yet tried: a person's spoken request, or Gemini on the real robot.**

Your own instructions go in `prompt.txt` (read when the loop starts; Gemini only). The robot always
speaks Vietnamese, whatever it thinks it heard (`DOING` in `brain.py`). The backup voice (Piper) speaks Vietnamese only.

Music, whether started by voice or from the phone app, pauses for a conversation and resumes after it. A chat
interrupted by music is carried on, not started afresh.

While music plays the robot holds still (head, body and antennas at zero, face following off); it follows faces again
when the music stops or pauses. This needs the voice loop and the music service running.

## Memory and actions (with Gemini only)

- `memory.py`: facts the person asked to be remembered, plus the last 8 exchanges for 24 hours, as text in
  `robot/data/memory.json` (ignored by Git). **Both are sent to Google** at the start of each session. `MEMORY = False`
  turns it off. Show: `python3 robot/memory.py`; delete: `python3 robot/memory.py --erase`.
- `actions.py`: the fixed list the model may call: remember, forget, play or stop music (real robot only), volume,
  head direction, antenna wiggle, `wifi_info` (which Wi-Fi it is on and how strong), go to sleep. Asleep (motors off,
  by voice or from the phone), it does not speak first at set times or on seeing a face; the phone button still works. Phone reminders are not connected.

## Wi-Fi and settings (in `music_service.py`, written 7 December 2026, **not yet tried on the real robot**)

- `POST /wifi/status | /wifi/scan | /wifi/connect`: the phone's Wi-Fi screens. Connecting goes through the robot's own
  daemon (`/api/wifi/*`, on localhost) so the password never appears in a URL on the network; it is not logged or sent back.
  A wrong password makes the daemon fall back to its own hotspot `reachy-mini-ap`.
- Weak connection: signal under 35 %, no route to Google, or a connection taking over 2 s. The phone shows a warning on its
  front screen. If Gemini fails while the Wi-Fi is weak, the robot says `config.WEAK_NET` instead of the usual apology.
- `POST /settings/get | /settings/set`: kept in `~/deskmate/settings.json`. `announce` (default on) switches the spoken title between songs.

## Advanced menu (phone app: Settings, bottom button; hold 2 s to open)

`music_service.py` answers `POST /admin/stats` (addresses, load, memory, disk, temperature, request counts), `/admin/test`
(service, daemon, Wi-Fi, Internet, Gemini key present, voice loop, memory, motors, microphone, speaker, disk) and
`/admin/password` (runs `passwd` in a terminal and answers it; needs the current password; 5 wrong tries lock it for
10 minutes). Only the login password changes, not the user name. Text arriving from the phone is cleaned (`clean()`).
The password travels over plain HTTP on the home network, like every phone request. Not yet tried on the real robot.

## Wake phrase

Two methods:

- **Speech recognizer** (used until you train): the recognized text must be the phrase (`wakeword.py`, tones ignored).
  A synthetic voice saying "chuột bạch" was never matched in 10 tries ("một bảy", "một bệnh", ...). Real speech is unmeasured.
- **Trained detector** (`oww.py`): [openWakeWord](https://github.com/dscripka/openWakeWord)'s feature models plus our own small
  classifier. openWakeWord officially supports only English, so this is our adaptation. The loop uses it automatically once
  `models/openwakeword/wake_classifier.pkl` exists for the current `WAKE_WORD`.

To train, stop the voice loop and run this in your own terminal (30 phrases, then 2 minutes of other talk):

```bash
env_reachy/bin/python robot/train_wakeword.py --robot
```

The audio stays in memory; only the classifier is saved. **Not yet run with a real voice.** A run on synthetic voices only,
with little variety, caught 90% and fired on 11 of 30 other phrases. `--robot` records from the robot's microphone (without it,
the Mac's). Train for the people who will use it.

openWakeWord is installed from a local clone (`pip install --no-deps -e ~/openWakeWord`). The two feature models
(`melspectrogram.onnx`, `embedding_model.onnx`, from its v0.5.1 release) are in `models/openwakeword/`.

## Privacy

- While waiting for the wake phrase, audio is processed on the Mac and not saved.
- After the wake phrase or a greeting, **the person's voice audio goes to Google**. Google's pricing page says free-tier data
  may be used to improve its products and paid-tier data is not; check which tier the key is on before real users.
- In the fallback, the recognized words go to Anthropic.
- The terminal shows what was said. If you redirect it to a file, delete the file.
- The camera is used only if `CAMERA_CONSENT = True` (default False), only during a conversation, for face position.

## Robot notes

- Antenna-only moves use `/move/set_target`. **Do not use `/move/goto`** for them: it makes the head sink.
- The swing was jerky when driven over Wi-Fi and smooth when run on the robot.
- The loop does not change the speaker volume: it is whatever the phone's slider (or a spoken request) last set. It has
  dropped by itself before, so check the slider if the robot seems quiet.
- Face tracking is the robot's built-in one; the head follows while the loop runs (`FACE_FOLLOW`).
- Replies: the voice is sent to Gemini while it is being spoken; first sound came 1.3-1.7 s after the request ended,
  on top of the quiet that ends a request (measured with a synthetic voice).

## Files

| File | Purpose |
|---|---|
| `voice_loop.py` | the whole loop and the local trigger |
| `listen_loop.py` | idle, wake, request, follow-up states |
| `wakeword.py`, `oww.py`, `train_wakeword.py` | wake phrase: text match, trained detector, training |
| `gemini_live.py`, `brain.py` | Gemini Live replies; Claude fallback and greeting prompt |
| `mac_audio.py` | Mac microphone and speakers for the simulator |
| `cues.py`, `tracking.py`, `listener.py` | antenna signal, face tracking, assembly for a future robot-side app |
| `music_service.py` | music player service that runs on the robot (started by hand, port 8780) |
| `config.py` | settings |
| `upstream_scaffold/`, `NOTICE.md` | reference code and third-party notes |

## Models and licenses

- Vietnamese Zipformer 30M int8 recognizer (`hynt/Zipformer-30M-RNNT-6000h`): **CC BY-NC-ND 4.0**, non-commercial.
- Silero voice detector: MIT. Piper `vais1000` voice: CC BY 4.0 (its espeak-ng data is GPL-3).
- openWakeWord code: Apache 2.0.

## Tests

The tests are in `testdata/`, which Git ignores, so they exist only on this computer. From the project root:

```bash
env_reachy/bin/python -I -m unittest discover -s testdata/python/robot
```

90 tests passed on 5 December. Some use the real models with a synthetic voice, and the one that wakes on a synthetic
"bá khí" is unreliable: it fails on some runs. The Mac audio, trained detector and training script have no unit tests.

The tests for hearing are in Git: `env_speech/bin/python -m unittest discover -s robot/tests`. To make `env_speech`:
`uv venv --python 3.12 env_speech && uv pip install --python env_speech/bin/python numpy sherpa-onnx==1.12.40 websockets certifi`.

## Measuring how well it hears

`hearing_bench.py` (its first lines explain every command) records people who agreed, plays sentences beside the robot under
different movements, noises and sound-processor settings, and counts wrong words and sentences cut in two. Recordings stay in
`testdata/hearing/` on this computer. Results so far: `docs/nghe-2026-12-25.md`.

## Not done

Running the loop on the robot itself, installing the models there, app packaging and startup, and measuring false
activations from TV or background talk.

## Logs

`voice.log` (with `--quiet`) and `music_service.out` in `~/deskmate` start each line with the date, time and time zone. `start.sh` sets `TZ=Asia/Ho_Chi_Minh`, which also decides when the robot speaks first and its quiet hours (the system journals stay on the robot's own zone). `start.sh` adds to them rather than overwriting. To read the system journals: `journalctl -u reachy-mini-daemon -b -o short-iso`.

## Full self-test

`selftest.py` really uses every part of the robot (29 checks: services, Wi-Fi, Bluetooth, Gemini, speech recognition, speaker, microphone, music, camera, movements, sleep and wake). Run it from the top of Settings in the app, from the second first-run step, or on the robot with `python3 ~/deskmate/selftest.py`. The robot moves and makes sounds. It needs a copy next to `music_service.py` (`~/deskmate/` and `~/deskmate/app/robot/`). Joining Wi-Fi, changing the password and updates are not tried.

## Timers, sleeping, instructions

- "Sau 2 phút mở nhạc" / "9 giờ tắt nhạc" / "nửa tiếng nữa nhắc bác tắt bếp": `set_timer` (see `timers.py`). A due timer waits until no conversation is on. They are kept in `robot/data/timers.json`; one that came due more than 15 minutes before a restart is dropped.
- Told to sleep while music or radio plays, the robot first asks whether to keep it playing. No answer: it sleeps and the audio carries on.
- The AI's instructions can be read and changed in the app (Settings > Nâng cao). The built-in text is written to `~/deskmate/prompt_default.txt` at start; a changed one is `~/deskmate/prompt_custom.txt` and applies from the next conversation.

## The activation phrase

"xin chào" unless changed in the app (Settings > Câu gọi robot): 2 to 4 Vietnamese syllables, said on their own. It is kept in `~/deskmate/settings.json` and the voice loop picks it up within a few seconds. `wakeword.py` must also be copied next to `music_service.py`.

In the app's first run, the step before the spoken introduction shows the phrase (changeable there), asks the person to call the robot, and says when the robot has heard it (`/woke`); leaving the step ends that conversation (`/hush`).

## Waking by an antenna

While asleep, pushing an antenna more than 25 degrees (`config.ANTENNA_DEAD_ZONE_DEG`) wakes the robot at once, as the wake phrase does. Smaller movements are ignored, and watching starts 4 s after it falls asleep. Switch: app, Settings > "Gạt ăng-ten để đánh thức".

## Family Telegram bot, name and age

- Set up in the app (Settings, or the first run): make a bot with @BotFather, paste its token, press "Thêm người nhà", and the family member sends the bot the 6-digit number followed by who they are (for example `con trai Minh`). Only people who joined that way are heard.
- A family message is read to the person, who may answer ("send_to_family"). It waits during a conversation and in the quiet hours. No tool can run while it is being read.
- Alerts: the person asks for help or says they fell or are in pain (`alert_family`, only during a conversation), and a medicine reminder nobody answered (sent by the phone, which must be on the home Wi-Fi).
- An alert carries a button, "Tôi đã nhận, đang lo". Until a family member presses it, it is sent again every 2 minutes, at most 5 times (every 20 s while it reaches no one). The robot then tells the person who is on it, also at night. An alert does not survive a restart of the music service.
- Cries for help ("cứu tôi với", "bị ngã", "khó thở", see `phrases.py`) are also matched by the local recognizer, in a conversation or not, without waiting for the model. A TV can set this off. If the message cannot be sent, the robot says so and suggests 115.
- Messages go through Telegram's servers. The token is in `~/deskmate/telegram.json` (mode 600).
- The first-run talking part starts by asking name and age; both are told to the model.
- `telegram.py` must be copied next to `music_service.py` as well.

## From mini-care-robot

Ideas taken from https://github.com/qbsura/mini-care-robot (see `NOTICE.md`):

- `weather.py` (Open-Meteo, no key; `WEATHER_PLACE` is the default place), `search.py` (Google Search through Gemini), `moves.py` (recorded gestures and dances), `phrases.py` (cries for help, "dừng lại", "tắt nhạc"), `denoise.py` (microphone noise suppression, `DENOISE`).
- `remember_item`: "bác để sổ đỏ trong tủ gỗ", later "sổ đỏ đâu?". Kept with the other memories, so **also sent to Google**.
- VOV1, VOV2, VOV3 and VOV Giao thông play from their own addresses; other stations still come from the Radio Browser directory.

Not taken: Zalo messages, medicine reminders kept on the robot (the phone keeps them), the separate server.

## Waits the owner can change

The app's advanced menu changes seven waits (`DELAYS` in `music_service.py`): quiet before a request counts as finished, how long it listens after an answer, a pause before carrying out a command, a pause before going to sleep, how long asleep before the antennas are watched, and the two face-greeting waits. They are kept on the robot and apply within a few seconds.

## Cutting in

While a live reply plays, saying the wake phrase or simply talking (for `interrupt` seconds without a gap) stops it. Each has a switch in the app. Talking over it can also be set off by what the echo canceller lets through of the robot's own voice, or by a TV: switch it off or raise the seconds if it stops by itself. Short fixed lines (hello, goodbye, reminders) cannot be cut.
