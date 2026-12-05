# Mini Elderly Deskmate: local demo

> The Vietnamese companion for elderly people on the Reachy Mini is in [`robot/`](robot/README.md) (voice loop), [`android/`](android/README.md) (phone app) and [`reachy-mini-mcp-local/`](reachy-mini-mcp-local/LOCAL.md) (Claude control). The rest of this page describes the earlier local speech demo.

A speech loop for a child-friendly English tutor robot: microphone → speech-to-text → reply → text-to-speech, with experimental pronunciation marking. Everything except the optional Claude reply runs on this computer.

**Status: demo, not a product.** Pronunciation scores are validated only on synthetic voices and 40 native-speaker clips, never on children.

## Quick start

```bash
bash setup.sh                           # Python 3.12 env in ./env312 + all packages (needs conda or python3.12)
./env312/bin/python download_models.py  # Auden, Whisper-small, English and Vietnamese voices (~2 GB, once)
./env312/bin/python app.py              # then open http://localhost:8000
```

In VS Code: **Terminal → Run Task** has the same three steps, and **Run and Debug** has launch configs for the web demo and the command-line loop. Select the `env312` interpreter if VS Code asks.

## Reply brain (what answers after speech-to-text)

| `TUTOR_BRAIN` | What it does |
|---|---|
| `echo` (default without a key) | repeats what it heard |
| `claude` | Claude tutor through the Anthropic API (demo); needs `ANTHROPIC_API_KEY` |
| `smollm` | local SmolLM (intended for the product, **untested**) |

Copy `.env.example` to `.env` and put your key there. The key stays on this computer. Only transcribed text, never audio, goes to a reply brain.

## Files

| File | Purpose |
|---|---|
| `app.py`, `web/index.html` | local web demo (conversation, say-the-word drill, word marking) |
| `loop.py` | command-line version; also holds the Auden speech-to-text and voice classes |
| `brain.py` | pluggable reply backends |
| `pron.py` | experimental pronunciation scoring (Whisper decoder with and without audio) |
| `calibrate_marks.py`, `testdata/python/app/test_pron.py`, `test_lambda.py` | checks used to pick thresholds (`testdata/` is local only, ignored by Git) |
| `discover.py`, `fetch_audio.py`, `make_clips.py` | small private test-audio tools |
| `download_models.py`, `setup.sh` | setup |

## Gotchas

* Python must be **3.12**: Auden pins `numpy<2`.
* `k2` needs a CPU wheel that matches the PyTorch version (pinned in `requirements.txt`).
* `sherpa-onnx` stays on 1.12.x because 2.x dropped the built-in phonemizer needed by the Piper voices.
* `app.py` runs the Hugging Face cache offline; run `download_models.py` first.
* Piper's own Python package failed on macOS arm64 (wrong bundled data path), hence sherpa-onnx.
* Piper voices carry their own licences; check them before shipping a product.
