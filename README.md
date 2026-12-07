# Mini Elderly Deskmate

A voice-first Vietnamese companion for elderly people, on a Reachy Mini Wireless desktop robot, with an Android phone app.

| Folder | What it is |
|---|---|
| [`robot/`](robot/README.md) | the voice loop that runs on the robot (wake phrase, Gemini Live replies, music, memory, reminders) |
| [`android/`](android/README.md) | the phone app (home screen, volume, medicine reminders, music, memory settings) |
| [`reachy-mini-mcp-local/`](reachy-mini-mcp-local/LOCAL.md) | the tool that lets Claude Desktop control the robot |
| [`survey/`](survey/) | a short, large-print survey for older people (`make.py` builds the PDF) |
| `brain.py` | fallback reply backends used by the voice loop |
| `reachy_check.py` | health check for a Reachy Mini on the network |

Keys live in a local `.env` (copy `.env.example`); it is never committed. `robot/data/` (what the robot remembers about people) is never committed either.
The earlier English-tutor speech demo has been removed; it is still in git history.
