"""Settings for the robot-side listener."""
WAKE_WORD = "xin chào"       # an activation phrase, not a name; said on its own, then the request follows
WAKE_ALLOW_COMMON = True     # the owner chose an everyday greeting: expect it to wake on greetings between people
ASK = "Dạ, bác cần gì ạ?"      # said when the wake phrase cuts into music ("" = just listen)
WAIT = "Bác chờ con một chút nhé."   # said before carrying out a command, except going to sleep ("" = say nothing)
WEAK_NET = "Mạng Wi-Fi đang yếu nên con chưa trả lời được. Bác nhờ người nhà xem giúp mạng nhé."   # said instead of the apology when the Wi-Fi is weak
SLEEP_AFTER_S = 0.0        # pause between the end of the goodnight and the head going down
END_SILENCE_S = 0.8       # quiet needed before a request counts as finished (see listen_loop.py)
# Other texts the recognizer produces when someone says the phrase. Empty until we have real recordings of
# the real speakers: real speech has not been measured yet (see README).
WAKE_ALIASES = []
HELLO = "Chào bác, cháu nghe đây ạ."   # said after the wake phrase, before listening ("" = say nothing)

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
MEMORY = True                      # remember facts and recent talk between conversations (robot/data/memory.json; sent to Google)
VOICE_DBFS = -12                   # average level of the robot's voice while talking (see reachy-mini-mcp-local/src/speech_worker.py)
GOODBYE = ["tạm biệt", "chào tạm biệt", "dừng lại", "thôi nhé", "hẹn gặp lại"]   # saying one of these ends the conversation

# When the robot starts talking by itself (triggers.py). It also greets once when the voice loop starts.
CHECKIN_TIMES = ["08:00", "19:00"]
QUIET_HOURS = ("21:00", "07:00")   # no set-time or face greetings in these hours
FACE_FOLLOW = True                 # the head follows the face while the loop runs
FACE_GREET = True                  # CAMERA ON WHILE WAITING: greet someone the camera sees (position only, nothing saved)
FACE_AWAY_S = 300                  # "someone came back" means no face for this long before
FACE_GAP_S = 3600                  # and no conversation for this long

# Waking a sleeping robot by moving an antenna by hand (can be switched off in the app)
ANTENNA_DEAD_ZONE_DEG = 25         # smaller movements are ignored: a bump of the table, a brush, the antenna settling
ANTENNA_SETTLE_S = 4.0             # after it falls asleep, wait this long before watching
