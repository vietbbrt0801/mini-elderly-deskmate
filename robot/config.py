"""Settings for the robot-side listener."""
WAKE_WORD = "chuột bạch"     # an activation phrase, not a name; said on its own, then the request follows
END_SILENCE_S = 1.5       # quiet needed before a request counts as finished (see listen_loop.py)
# Other texts the recognizer produces when someone says the phrase. Empty until we have real recordings of
# the real speakers: real speech has not been measured yet (see README).
WAKE_ALIASES = []

# Camera use. OFF by default: the robot's face tracking uses the camera, so it only runs when the user has agreed.
# It runs only during a conversation (after the trigger phrase until the conversation ends) and reports a face
# position only: no identity, no pictures saved by this code.
CAMERA_CONSENT = False
TRACKING_WEIGHT = 1.0      # 0..1, how strongly the head follows a face (1.0 was tried on the real robot)

# The voice loop (voice_loop.py)
ROBOT_HOST = "reachy-mini.local"   # used for the daemon API (port 8000) and for ssh as user pollen
LLM_BACKEND = "claude-cli"         # "claude-cli": the `claude` command with your own login, no API key. "api": needs ANTHROPIC_API_KEY
LLM_MODEL = "haiku"                # the cli's model name; for "api" use a full model id such as claude-haiku-5-5
LIVE = True                        # replies by Gemini Live (needs GEMINI_API_KEY in .env); if it fails the robot falls back to LLM_BACKEND + Piper
LIVE_MODEL = "gemini-2.5-flash-native-audio-preview-12-2025"   # cheapest Live model: audio $3/M in, $12/M out (25 tokens/s); text $0.50/$2
LIVE_VOICE = "Kore"
SPEAKER_VOLUME = 100              # the robot's speaker volume is raised to this before it speaks (it has dropped to 62 on its own)
VOICE_DBFS = -12                   # average level of the robot's voice while talking (see reachy-mini-mcp-local/src/speech_worker.py)
GOODBYE = ["tạm biệt", "chào tạm biệt", "dừng lại", "thôi nhé", "hẹn gặp lại"]   # saying one of these ends the conversation
