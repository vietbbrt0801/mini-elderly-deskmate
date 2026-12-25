"""Settings for the robot-side listener."""
WAKE_WORD = "xin chào"       # an activation phrase, not a name; said on its own, then the request follows
WAKE_ALLOW_COMMON = True     # the owner chose an everyday greeting: expect it to wake on greetings between people
ASK = "Dạ, cháu nghe đây ạ."      # said when the wake phrase cuts into music ("" = just listen)
WAIT = "Bác chờ cháu một chút nhé."   # said before carrying out a command, except going to sleep ("" = say nothing)
WEAK_NET = "Cháu đang không vào được mạng nên chưa trả lời được. Bác nhờ người nhà xem giúp Wi-Fi của cháu nhé."   # said instead of the apology when the Wi-Fi is weak
SLEEP_AFTER_S = 0.0        # pause between the end of the goodnight and the head going down
END_SILENCE_S = 1.5       # quiet needed before a request counts as finished (see listen_loop.py)
# Other texts the recognizer produces when someone says the phrase. Empty until we have real recordings of
# the real speakers: real speech has not been measured yet (see README).
WAKE_ALIASES = []
# Fixed lines are written with "bác" and "cháu"; a form of address chosen by the person replaces them (phrases.address).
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
LIVE_MODEL = "gemini-3.8-live"   # cheapest Live model: audio $3/M in, $12/M out (25 tokens/s); text $0.50/$2
LIVE_VOICE = "Kore"
# docs/khung-hoi-thoai.md: hear + think with a text model, speak with a speech model that reads only the written words
# (one fixed voice; the code picks the mode and checks each line). The live model stays as the backup for any failure.
ENGINE = "live"                  # "cascade" or "live"
CASCADE_THINK = ["gemini-3.1-flash-lite", "gemini-3.8-flash"]    # the first that answers; lite: about 1-2.5 s to the words
CASCADE_SPEAK = "gemini-3.8-flash-tts"
MEMORY = True                      # remember facts and recent talk between conversations (robot/data/memory.json; sent to Google)
VOICE_DBFS = -15                   # average level of the robot's voice while talking (see reachy-mini-mcp-local/src/speech_worker.py)
VOICE_GAIN_MIN = 0.3                # the robot's voice is turned down at most to this much of its own level (1.0 = never quieter)
VOICE_GAIN_MAX = 7.0                # and turned up at most to this much
# The microphone's own sound processor (XVF3800). As delivered it filters so hard that words are damaged; these are the values
# Pollen uses in its own conversation apps (the phone version: speech from across the room, echo suppression on).
# They last until the robot is switched off. {} = leave the processor alone.
# PP_MIN_NS 0.4 with PP_MIN_NN 0.6 took 5 dB off the room noise, but the voice came out distorted (tried 21 December 2026): keep 0.8.
MIC_CHIP = {"PP_AGCMAXGAIN": [16.0], "PP_MIN_NS": [0.8], "PP_MIN_NN": [0.8], "PP_GAMMA_E": [0.5], "PP_GAMMA_ETAIL": [0.5],
            "PP_NLATTENONOFF": [1], "PP_MGSCALE": [1.0, 1.0, 1.0]}
MIC_CHANNEL = 0                    # which of the two channels is listened to: 0 the usual sound, 1 what AUDIO_MGR_OP_R in MIC_CHIP puts there
# Pollen's issue 1334: speech became unintelligible while the motors moved. On this robot slow movements made no measurable extra
# noise (25 December 2026); whether they make the words less clear is not measured yet: hearing_bench.py replay decides.
STILL_IN_TALK = True               # the head does not follow faces during a conversation
LISTEN_SWAY = False                # True: one antenna swings all the time while listening; False: it is raised and held still
# Words people often say to the robot: its own recognizer leans towards them when the sound is unclear.
# Measured on commands in noise: 29 of 56 exactly right instead of 22, and nothing heard that was not said in 43 ordinary recordings.
HOTWORDS = ["nhạc trẻ", "nhạc đỏ", "nhạc vàng", "bolero", "dân ca", "ví giặm", "cải lương", "tắt nhạc", "mở nhạc", "dừng nhạc", "đổi bài",
            "to lên", "nhỏ lại", "thời tiết", "nghệ an", "mấy giờ", "đau ngực", "khó thở", "cứu tôi", "gọi con", "uống thuốc",
            "huyết áp", "dinh dưỡng", "người già", "ra đi ô", "mở ra đi ô", "nghe đài", "mở đài", "tắt đài", "kể chuyện", "cổ tích",
            "bị ngã", "vừa bị ngã", "tức ngực", "đau quá", "huỷ nhắc", "huỷ hẹn", "dừng quay", "quay đầu", "giá vàng", "vặn nhỏ", "vặn to",
            "cặp kính", "để kính"]
# "radio" is written as it is said. No words that end things ("đi ngủ", "tạm biệt"): a wrong lean there costs most.
MEDICINE_AGAIN_MIN = 10            # a medicine reminder is repeated this often until they say they have taken it ...
MEDICINE_ROUNDS = 6                # ... at most this many times in all
HOTWORDS_SCORE = 2.0               # 0 = do not lean
DENOISE = "off"                     # noise suppression on the microphone: "off", "webrtc" (lightest) or "gtcrn" (small neural net); see denoise.py
DENOISE_DIR = "~/deskmate/denoise" # where the robot keeps the webrtc package and the gtcrn model
WEATHER_PLACE = ""                  # town or province for the weather when no place is said, e.g. "Vinh"; empty: the robot asks
GOODBYE = ["tạm biệt", "chào tạm biệt", "dừng lại", "thôi nhé", "hẹn gặp lại"]   # saying one of these ends the conversation

# When the robot starts talking by itself (triggers.py). It also greets once when the voice loop starts.
CHECKIN_TIMES = ["08:00", "19:00"]
QUIET_HOURS = ("21:00", "07:00")   # no set-time or face greetings in these hours
MUSIC_BACK_S = 60          # music paused for a talk longer than this stays off: coming back minutes later, it seems to start by itself
HEART_RATE = False                 # off: the robot sees the band but cannot connect, and its radio is shared with the Wi-Fi. read a wrist band's heart rate over Bluetooth when the `bleak` library is there
HEART_BAND_ADDRESS = ""            # "AA:BB:CC:DD:EE:FF" to use only that band; empty: the nearest one broadcasting heart rate
HEART_BAND_NAME = ""               # or part of its name, e.g. "Band 10"
FACE_FOLLOW = True                 # the head follows the face while the loop runs
# Someone sits near the robot, quiet: now and then one short line that asks nothing, so the robot feels like company.
# Few on purpose: older users found robots that talk too often tiring (Satake 2026, ElliQ in Broadbent 2024).
PRESENCE_SEEN_S = 10 * 60          # a face seen this long without a break
PRESENCE_AFTER_TALK_S = 60 * 60    # and no conversation for this long
PRESENCE_GAP_S = 90 * 60           # and at least this long since the last such line
PRESENCE_PER_DAY = 3               # at most this many a day (with the 08:00 and 19:00 check-ins); never 21:00-07:00 or over music
PRESENCE_IGNORED = 2               # this many in a row with no reply: none for the rest of the day
FACE_GREET = True                  # CAMERA ON WHILE WAITING: greet someone the camera sees (position only, nothing saved)
FACE_AWAY_S = 300                  # "someone came back" means no face for this long before
FACE_GAP_S = 3600                  # and no conversation for this long

# Waking a sleeping robot by moving an antenna by hand (can be switched off in the app)
ANTENNA_DEAD_ZONE_DEG = 25         # smaller movements are ignored: a bump of the table, a brush, the antenna settling
ANTENNA_SETTLE_S = 4.0             # after it falls asleep, wait this long before watching
