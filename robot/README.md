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

Make the robot start a conversation at any time:

```bash
curl -X POST localhost:8790/initiate -d '{}'
```

With `{"text": "..."}` the line is read exactly, by the Piper voice (for reminders).

## What happens in a conversation

1. The wake phrase, said on its own: **chuột bạch** (`WAKE_WORD` in `config.py`).
2. One antenna swings while the robot listens; 1.5 s of quiet ends the request.
3. The request's audio goes to Gemini Live, which answers in speech. The microphone is ignored while the robot talks.
4. Follow-ups need no wake phrase. 8 s of quiet, or "tạm biệt", ends the conversation.

If Gemini fails or there is no key, the recognized words go to Claude (`claude -p`) and Piper speaks the reply.

## Replies: Gemini Live (`gemini_live.py`)

- Model `gemini-2.5-flash-native-audio-preview-12-2025`, voice `Kore` (`LIVE_MODEL`, `LIVE_VOICE`; `LIVE = False` turns it off).
- Key: `GEMINI_API_KEY` in `.env` at the project root. It is read at start and never printed.
- Price on Google's page when checked: audio $3 per million tokens in, $12 out (25 tokens per second); text $0.50 in, $2 out.
- One session per conversation, so the model remembers earlier turns.
- Tried live: spoken greetings in the simulator. **Not yet tried: a person's spoken request, or Gemini on the real robot.**

## Wake phrase

Two methods:

- **Speech recognizer** (used until you train): the recognized text must be the phrase (`wakeword.py`, tones ignored).
  A synthetic voice saying "chuột bạch" was never matched in 10 tries ("một bảy", "một bệnh", ...). Real speech is unmeasured.
- **Trained detector** (`oww.py`): [openWakeWord](https://github.com/dscripka/openWakeWord)'s feature models plus our own small
  classifier. openWakeWord officially supports only English, so this is our adaptation. The loop uses it automatically once
  `models/openwakeword/wake_classifier.pkl` exists for the current `WAKE_WORD`.

To train, stop the voice loop and run this in your own terminal (30 phrases, then 2 minutes of other talk):

```bash
env_reachy/bin/python robot/train_wakeword.py
```

The audio stays in memory; only the classifier is saved. **Not yet run with a real voice.** A run on synthetic voices only,
with little variety, caught 90% and fired on 11 of 30 other phrases. It is trained with the Mac microphone, so train again
for the robot's microphone and for the people who will use it.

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
- The speaker volume has dropped by itself; the loop raises it to `SPEAKER_VOLUME` before speaking.
- Face tracking is the robot's built-in one (`/media/tracking/enable`); tried once on the real robot, followed well.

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

## Not done

Running the loop on the robot itself, installing the models there, app packaging and startup, and measuring false
activations from TV or background talk.
