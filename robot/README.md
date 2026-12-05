# Robot-side listening (work in progress)

Design: everything the user says or shows goes in through the robot. The phone is only used to type
in medicine reminders and settings. This folder holds the logic that runs on the robot, following the
layering in `upstream_scaffold/ARCHITECTURE.md`: a local always-on reflex layer first.

## Activation phrase
`chuột bạch` (set in `config.py`; earlier it was `bá khí`, which the notes below measured). It is a trigger, not the robot's name. It is two everyday syllables
("ba" = father/three, "khí"), so it only counts when it is the whole utterance: say "Bá khí", pause
briefly, then say the request. "Bá khí" run into a command, or inside a sentence ("ba khi nào về"),
is ignored on purpose. The antennas signal that it is listening (`cues.py`).
Tested only on typed sentences, not on real speech or the recognizer.

## Built and tested (no models needed)
- `wakeword.py`: decides whether recognized text contains the activation word, ignoring tones and
  accent marks, tolerating one wrong letter in long words, and refusing activation words that are
  too short or too common. Tests use "Mi Ni" as a stand-in, not the project's word.
- `listen_loop.py`: the idle -> wake -> request -> follow-up state machine. Waits 1.5 s of quiet
  before treating a request as finished, ignores long speech while idle, pauses while the robot
  speaks, and keeps no audio after transcribing.
- `cues.py`: the listening signal. After "bá khí" ONE antenna swings back and forth (the other stays at
  rest) until the person's speech has ended (the 1.5 s of quiet that finishes a request) or the
  conversation ends quietly; then it eases back to rest. It uses the daemon's `/move/set_target` with
  antennas only. **Do not use `/move/goto` for antenna-only moves**: with no head pose, `goto` takes the
  head's measured pose as its target, so each call re-pins the head to where gravity has let it sag and the
  head creeps downward (seen on the real robot, 2 Dec; the project owner noticed it). With `set_target`
  the head stayed exactly still through an 8 s swing on the real robot. Run from another computer over Wi-Fi the swing was
  jerky; run on the robot itself it looked smooth (the owner's judgement). `Cues.swing(deg1, deg2, speed_deg_s, seconds)`
  takes two angles and a speed (limits: +-90 deg, never faster than 0.2 s per swing). Which physical side is
  "first" and whether people read the swing as "listening" are not known (`SIDE` in `cues.py`).
- `python -I -m unittest discover -s tests` (uses the project's `env_reachy`): 48 tests pass.

## First test with the real models (Mac, synthetic voice only)
Models are in `models/` (Vietnamese Zipformer 30M int8 recognizer, from the sherpa-onnx `asr-models`
release, origin `hynt/Zipformer-30M-RNNT-6000h`, **CC BY-NC-ND 4.0**; and `silero_vad.onnx`, MIT).
- Real Vietnamese speech (3 sample clips) and the Piper sentences were transcribed correctly.
- With the real recognizer and voice detector wired into the listener, everyday sentences and normal talk
  did not trigger it.
- The recognizer did NOT hear "bá khí" correctly: it wrote "CÓ KHIẾN" and "QUÁ KHÍ" ("bá" is a rare word).
  So the trigger did not fire. This used a synthetic Piper voice, not real people. Next step: record the
  real speakers saying the phrase and fill `WAKE_ALIASES` in `config.py` from what the recognizer writes
  (or choose a phrase of more common syllables, or try hotword boosting).

## Face tracking (robot's built-in, tried on the real robot 2 Dec 2026)
The robot software has its own face tracking: `POST /media/tracking/enable` (body `{"weight": 1.0}`) and
`/media/tracking/disable`; the daemon status shows `face_target` (detected, x, y, roll). On the real robot
it found a face in 14 of 20 readings over 20 s and the head followed; the owner judged it "followed well".
It reports a face position only (no identity), and I read only those numbers, no images. Not tested:
other lighting, several people, lower `weight`, sleep turning it off, and the overshoot to pitch 0.32 when
the face was briefly lost. Wired into the listener by `tracking.py` / `listener.py` (tested with fake calls only): on after the
trigger phrase, off when the conversation ends quietly, and only if `CAMERA_CONSENT` in `config.py` is True
(False by default). Failures are logged and listening carries on; it is always switched off at the end.

## Not built yet
- Robot-side install of the same models and the aarch64 packages (not downloaded).
- Reading audio from the robot's microphones and playing speech through its speaker (SDK
  `media.get_audio_sample()` / `play_sound()`; read from the code, never run on the robot).
- The conversation brain (LLM), the Piper reply, the Reachy Mini app packaging and startup.

## Unverified on the real robot
Speed and heat of always-on listening on the Pi 4, false activations from TV or background speech,
whether the robot's microphones hear well enough across a room.

## Voice loop (voice_loop.py), 2 Dec 2026
`env_reachy/bin/python robot/voice_loop.py [--greet [TEXT]] [--debug-heard] [--no-llm] [--control-port 8790]`
Hands-free conversation with the robot, running on this Mac for now (it needs the Mac on, on the robot's network). The robot's
microphone is streamed over ssh through its shared input (`plug:reachymini_audio_sink`'s sibling `reachymini_audio_src`), so
the robot's own software and face tracking keep running. Voice detector + Vietnamese recognizer run here; the request goes to
Claude with `claude -p` (your login, no API key; see `brain.py` for the flags and why its input must be closed); the reply is
spoken on the robot with the louder Piper voice. Start it either by saying the wake phrase alone, or **from the robot**:
`--greet` at start, or `curl -X POST localhost:8790/initiate -d '{"text": "..."}'` any time (no text: Claude writes a greeting
for the time of day). The conversation then stays open for follow-ups (8 s of quiet ends it); "tạm biệt" ends it at once.
Stop it with `kill <pid>` (SIGTERM is handled; background jobs ignore Ctrl+C-style SIGINT). 86 tests pass (some use real models).
Tried live: the robot opened with a greeting Claude wrote, heard "xin chào", answered in ~2 s, and answered a second turn.
Not working reliably yet: the wake phrase "bá khí" (the recognizer spells it many ways: bá khí, quá khích, báo chí, bác khí,
có khiến ...); `WAKE_ALIASES` is empty; collect real spellings with `--debug-heard` and a person saying it.
Limits: each turn takes ~3-6 s (Claude), words of requests go to Anthropic, the recognizer is Vietnamese only, and log lines
printed to a file contain what people said, so delete them.
