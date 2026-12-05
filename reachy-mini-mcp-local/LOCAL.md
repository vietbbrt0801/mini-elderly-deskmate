# Local fork: Claude on the robot with no API key and no speech cloud

Fork of [jackccrawford/reachy-mini-mcp](https://github.com/jackccrawford/reachy-mini-mcp) (MIT, see LICENSE).
Claude (Desktop or Claude Code, signed in with your normal account) is the brain and calls the
robot's tools. No Anthropic API key is needed. This fork also replaces the Deepgram and xAI speech
services with the local Auden speech-to-text and Piper text-to-speech from the parent project.

## What changed
- `src/speech_worker.py` (new): local speech on this Mac with sherpa-onnx only, no PyTorch:
  Vietnamese Zipformer 30M recognizer (`../robot/models`, CC BY-NC-ND 4.0, Vietnamese only: English
  speech comes out garbled) and Piper voices (Vietnamese vais1000, English lessac) from `../tts_models`.
- `src/server.py`: `speak` and `listen` use the local worker when `REACHY_SPEECH=local` (the default
  when neither `XAI_API_KEY` nor `DEEPGRAM_API_KEY` is set); WAV playback uses the clip's real length.
- Fixed two upstream bugs: `look()` sent `z` in millimetres as metres, and `rest("wake")` /
  `rest("sleep")` did not enable the motors first (the robot could report success without moving).
- Daemon default is the robot: `http://reachy-mini.local:8000/api`.

## Setup (one time)
```bash
cd /Users/viet/mini-elderly-deskmate
python3 -m venv env_mcp && ./env_mcp/bin/pip install fastmcp httpx numpy      # the server (done)
env_reachy/bin/python -m venv env_speech && ./env_speech/bin/pip install sherpa-onnx==1.12.40 sherpa-onnx-core==1.12.40   # speech (done)
```
Restart Claude Desktop after editing `src/` so the running server picks the changes up.

## Add to Claude
Already in `claude_desktop_config.json` (server `reachy-mini`). For Claude Code:
```bash
claude mcp add reachy-mini \
  -e REACHY_DAEMON_URL=http://reachy-mini.local:8000/api \
  -e REACHY_SSH_TARGET=pollen@reachy-mini.local \
  -- /Users/viet/mini-elderly-deskmate/env_mcp/bin/python /Users/viet/mini-elderly-deskmate/reachy-mini-mcp-local/src/server.py
```

## Status (2 Dec 2026)
Tested on the real robot: `discover`, `rest("neutral")`, `speak` (Vietnamese, local voice; the robot
accepted the audio; whether it was audible is for the person in the room to confirm).
Not working yet: `listen` and `snap` need passwordless SSH to the robot (the Mac has never trusted its
key; do that yourself) and, for `listen`, a microphone level above 0 on the robot (it read 0).
Not tested: `show`, `look` after the fix, `rest("wake"/"sleep")` after the fix.
Limits: `listen` records a fixed number of seconds (no 1.5 s end-of-speech wait), and Claude acts only
when a message arrives, so this is a demo path, not an always-listening companion.

## Music (added 2 Dec 2026)
`src/music.py` plus tools `music_play`, `music_stop`, `music_pause`, `music_resume`, `music_volume`, `music_status`.
The player is GStreamer on the robot itself (started over SSH), playing into the robot's shared ALSA output
`reachymini_audio_sink`. Sources: radio (Radio Browser directory), podcasts (Apple search + RSS), a file on this
Mac (copied to the robot's /tmp), a direct link, and YouTube / YouTube Music through yt-dlp once it is installed.
Spotify is not built (its audio is protected; would need the robot to be a Spotify Connect speaker).

Tested on the real robot (2 Dec 2026): every function silently, then VOV3 audibly. **The speaker had to be at
volume 100 to be heard**: at 62 (front channels at -23 dB) the radio and beeps were not heard. The robot
resets its volume if its USB audio device restarts, so check it if music is silent. Tests: `tests/test_music.py`
(16, with fake network and ssh). Not done: pausing music while the robot speaks or listens, voice requests.

YouTube (2 Dec 2026): yt-dlp 2026.11.23 is installed in `env_mcp` only (the owner approved the download and
accepts that it goes against YouTube's terms). Search, links and music.youtube.com links work and a YouTube song
was heard on the robot. YouTube Music search is YouTube search for "<query> official audio" (yt-dlp cannot search
YouTube Music itself and cannot reach a Premium library). If yt-dlp stops working, update it:
`../env_mcp/bin/pip install -U yt-dlp` (a download: ask first). Restart Claude Desktop after changing `src/`.

## Live conversation (set up 2 Dec 2026, no API key: Claude in Claude Desktop is the LLM)
Restart Claude Desktop so the running server has the new code. One turn is: `speak("<short Vietnamese reply>", listen_after=20)`,
which speaks, pauses music, then listens until the person has been quiet for 1.5 s (waits up to 10 s for them to
start) and returns `Heard: <text>`. Reply to that with the next `speak(..., listen_after=20)`. `listen(20)` alone hears
without speaking. Speech-to-text is Vietnamese only (the Zipformer model) and was unreliable in the first live test, so
keep replies short, repeat back what was heard when it matters, and ask again when the text is nonsense.
Claude acts only when a tool call returns, so each turn costs one round trip (several seconds); it is not hands-free.
`face_tracking(true)` turns the robot's face tracking on (only with the user's agreement); listening pauses the camera
for a few seconds and the server switches tracking back on afterwards if it was turned on with this tool.
Tested 2 Dec 2026: `listen` heard a person, `speak(..., listen_after)` spoke and listened again; the recognized text
("Cảm ơn mày đâu", "Cháu còn lại") was not confirmed to match what was said.

## Voice loudness (2 Dec 2026)
Piper's voice averaged about -15 to -18 dBFS while talking, quiet on the robot's speaker. `speech_worker.py` now raises
the average to `REACHY_VOICE_DBFS` (default -12) with a soft limiter (peaks stay under 0.95); the owner judged the
result loud enough. `speak` also raises the robot's speaker volume back to `REACHY_SPEAKER_VOLUME` (default 100,
"off" to skip) when it finds it lower, because the volume dropped to 62 on its own once (cause unknown).
