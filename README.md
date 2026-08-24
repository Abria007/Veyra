# Meeting Summarizer

A desktop app that takes a meeting video, transcribes it locally with
Whisper, and summarizes it using the Claude API — in whatever format you
choose (concise summary, detailed notes, bullet points, action items, or
a custom instruction you type in yourself).

## Features

- **Local transcription** — audio is extracted from your video with
  `ffmpeg` and transcribed on your own machine using OpenAI's Whisper.
  No audio ever leaves your computer for this step.
- **Flexible summarization** — pick a summary format from a dropdown, or
  write your own instruction (e.g. "summarize this as a 5-slide outline").
  Powered by the Claude API.
- **Handles long meetings** — transcripts over ~6,000 words are
  automatically chunked, summarized section-by-section, then combined
  into one final result in your chosen format.
- **Audio playback** — play/pause the extracted audio alongside the
  transcript and summary.
- **Responsive UI** — transcription and summarization run on background
  threads, so the window doesn't freeze during long operations.

## Requirements

- Python 3.9+
- [ffmpeg](https://ffmpeg.org/download.html) installed system-wide and
  available on your `PATH` (not a pip package)
- A Claude API key from [console.anthropic.com](https://console.anthropic.com/settings/keys)

## Installation

```bash
pip install -r requirements.txt
```

This installs:
- `openai-whisper` — local speech-to-text
- `anthropic` — Claude API client
- `pygame` — audio playback

### Installing ffmpeg

| OS | Command |
|---|---|
| macOS | `brew install ffmpeg` |
| Ubuntu/Debian | `sudo apt install ffmpeg` |
| Windows | Download from [ffmpeg.org](https://ffmpeg.org/download.html) and add it to your PATH |

## Setting your API key

Set it once as an environment variable so you're not prompted every time:

**macOS/Linux** — add to `~/.zshrc` or `~/.bashrc`:
```bash
export ANTHROPIC_API_KEY="sk-ant-your-key-here"
```
then `source ~/.zshrc` (or restart your terminal).

**Windows (PowerShell):**
```powershell
setx ANTHROPIC_API_KEY "sk-ant-your-key-here"
```
then close and reopen your terminal.

If the variable isn't set, the app will prompt you to paste your key at
startup instead. That key is only held in memory for the session — it's
never written to disk.

## Usage

```bash
python meeting_summarizer.py
```

1. **Select Video** — choose an `.mp4` file.
2. **Transcribe** — extracts audio and runs it through Whisper locally.
   This can take a while depending on video length and your machine.
3. Pick a **summary format** from the dropdown:
   - Concise Summary
   - Detailed Notes
   - Bullet Points
   - Action Items & Decisions
   - Custom (type your own instruction)
4. **Summarize** — sends the transcript to Claude and displays the
   result in the output panel.
5. Use **Play Audio** to listen back to the extracted audio at any time.

## Configuration

A few constants near the top of `meeting_summarizer.py` you may want to
tune:

| Constant | Purpose | Default |
|---|---|---|
| `WHISPER_MODEL_SIZE` | Whisper model size (`tiny`/`base`/`small`/`medium`/`large`) — bigger is more accurate but slower | `"base"` |
| `CLAUDE_MODEL` | Which Claude model to call | `"claude-sonnet-5"` |
| `CHUNK_WORD_THRESHOLD` | Transcript word count above which chunking kicks in | `6000` |
| `CHUNK_WORD_SIZE` | Words per chunk when chunking | `4000` |

## Known limitations / next steps

- The temporary extracted audio file (`temp_output.mp3`) isn't deleted
  after use — clean this up manually or add cleanup logic if disk space
  matters to you.
- Transcripts aren't cached to disk. If you want to re-summarize the same
  meeting in a different format later, you currently have to re-run
  Whisper transcription first.
- Only `.mp4` input is supported by the file picker; other video/audio
  containers would need the filter in `select_file()` updated.
