#!/bin/bash
# Starts the Reachy Mini simulator using this Mac's webcam, so face tracking can be tested.
# macOS asks Terminal for camera access the first time: click Allow. Output is also copied to a log file.
cd "$(dirname "$0")"
echo "Simulator with webcam on http://localhost:8002  (Ctrl+C to stop)"
./env_reachy/bin/python -m reachy_mini.daemon.app.main --mockup-sim --headless --fastapi-port 8002 2>&1 | tee /private/tmp/claude-501/-Users-viet-mini-elderly-deskmate/6003625f-ecd8-40a2-a59c-10dec0da2d58/scratchpad/sim_term.log
