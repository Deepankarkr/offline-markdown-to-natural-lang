# Offline Markdown-to-Speech (Kokoro ONNX, CPU)

Minimal offline FastAPI app that:

- lets you browse and upload a local Markdown (`.md`) file
- parses Markdown into speech-friendly text (skips code blocks)
- streams audio while synthesizing (no output file download needed)
- supports Play / Pause / Stop

![alt text](image.png)

## Requirements

- Python 3.11+
- CPU-only, offline model files:

  ```text
  models/kokoro/
  - kokoro-v1.0.int8.onnx (or kokoro-v1.0.onnx)
  - voices-v1.0.bin
  ```

Model download source (official releases):

```text
https://github.com/thewh1teagle/kokoro-onnx/releases
```

After installing dependencies and downloading model files once, the app runs fully offline.

## Setup (once)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Download the model files (one-time)

Download these two files from the Kokoro ONNX releases page and place them in `models/kokoro/`:

- `kokoro-v1.0.int8.onnx` (or `kokoro-v1.0.onnx`)
- `voices-v1.0.bin`

```text
models/kokoro/
- kokoro-v1.0.int8.onnx (or kokoro-v1.0.onnx)
- voices-v1.0.bin
```

Source (official releases):

```text
https://github.com/thewh1teagle/kokoro-onnx/releases
```

## Run

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`.

## Notes

- Markdown files must be UTF-8 text.
- Audio is streamed to the browser as raw 16-bit PCM; playback uses WebAudio.

## Troubleshooting

- If you see an error mentioning "pickled/object data", your `models/kokoro/voices-v1.0.bin` is not the official file. Re-download it from the releases link above.
