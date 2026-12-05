#!/bin/bash
# Starts the music service and the voice loop on the robot. What people say is never written to the log (--quiet).
cd "$HOME/deskmate" || exit 1
export PYTHONDONTWRITEBYTECODE=1
pgrep -f "[m]usic_service.py" >/dev/null || setsid nohup python3 music_service.py > music_service.out 2>&1 < /dev/null &
sleep 2
cd app && pgrep -f "[v]oice_loop.py" >/dev/null || PYTHONPATH="$HOME/deskmate/voice_lib" setsid nohup /venvs/mini_daemon/bin/python -u robot/voice_loop.py --host localhost --quiet > ../voice.log 2>&1 < /dev/null &
