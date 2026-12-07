# Mini Elderly Deskmate

A voice-first Vietnamese companion for elderly people, on a Reachy Mini Wireless desktop robot, with an Android phone app.

| Folder | What it is |
|---|---|
| [`robot/`](robot/README.md) | the voice loop that runs on the robot (wake phrase, Gemini Live replies, music, memory, reminders) |
| [`android/`](android/README.md) | the phone app (home screen, volume, medicine reminders, music, memory settings) |
| [`reachy-mini-mcp-local/`](reachy-mini-mcp-local/LOCAL.md) | the tool that lets Claude Desktop control the robot |
| `brain.py` | fallback reply backends used by the voice loop |
| `reachy_check.py` | health check for a Reachy Mini on the network |
