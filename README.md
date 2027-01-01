# WordArc — Voice-to-text for Windows

**Press `Ctrl+Space`, talk, press again. The text lands where you work — cleaned up.**

WordArc is a Windows dictation, transcription, and capture tool. It records your microphone (and, in meeting mode, your system audio too), transcribes it locally or through Gemini, polishes the result with an AI cleanup pass, and pastes it into whatever window had focus. It also includes standalone audio recording, multi-mode screen recording, screenshot capture with OCR read-aloud, and a text selection toolbar. No cloud clipboard, no account, no background upload of your audio.

![WordArc · Dictation](./docs/screenshots/01-dictation.png)

---

## Contents

- [What it does](#what-it-does)
- [Screens, one by one](#screens-one-by-one)
  - [1. Dictation](#1-dictation)
  - [2. Meeting](#2-meeting)
  - [3. Audio file](#3-audio-file)
  - [4. Speak](#4-speak)
  - [5. Audio recording](#5-audio-recording)
  - [6. Screen recording](#6-screen-recording)
  - [7. Screenshot](#7-screenshot)
  - [8. Text selection toolbar](#8-text-selection-toolbar)
  - [9. Settings](#9-settings)
  - [10. Dark theme](#10-dark-theme)
  - [11. Voice notes](#11-voice-notes)
- [Install](#install)
- [Command line](#command-line)
- [Build from source](#build-from-source)
- [Speech engines](#speech-engines)
- [Data and privacy](#data-and-privacy)
- [Project structure](#project-structure)
- [Troubleshooting](#troubleshooting)
- [License](#license)

---

## What it does

| Capability | Detail |
|---|---|
| **Push-to-talk dictation** | `Ctrl+Space` starts and stops; `Escape` discards without transcribing |
| **Quick voice notes** | record anywhere, get a titled, cleaned note with tags — pin, archive, export to Markdown |
| **Meeting mode** | microphone + system audio via WASAPI loopback, minutes-grade output |
| **Audio file transcription** | any file ffmpeg can read, with timestamps and `.srt` export |
| **Read aloud** | text-to-speech with speed and format control, saveable to a file |
| **Audio recording** | standalone microphone, system audio, or mixed stereo capture in WAV, MP3, or Opus with pause/resume |
| **Screen recording** | single screen, dual screen (side by side, separate files, or picture-in-picture), window, browser tab, or custom area with pause/resume |
| **Screenshot capture** | `Ctrl+Alt+S` region select, specific screen/window target picker, OCR read-aloud, clipboard, PNG/JPEG/JPEG XL |
| **Text selection toolbar** | select text in any app: copy, translate to Turkish, explain, summarise, speak |
| **Cleanup pass** | an AI model removes filler words, fixes punctuation and keeps meaning |
| **Local or cloud** | whisper on CPU/CUDA/Vulkan, Gemini batch or instant — your choice per mode |
| **Interface in 13 languages** | English default; switching reopens Settings, never restarts the app |

---

## Screens, one by one

The left rail groups WordArc into three sections — **Writing & Voice**, **Record & Screen**, and **System**. Each tool page opens its own contextual settings drawer from the top-right settings button, while shared options live under **Settings**.

### 1. Dictation

![Dictation](./docs/screenshots/01-dictation.png)

The default page, built around one button.

- `Start recording` — begins capture. The same action is bound to `Ctrl+Space` globally, so you can dictate into any application.
- **Microphone** selector with a `Reload` button, so a headset plugged in mid-session appears without a restart.
- **Speech language** for the dictation model.
- **Shortcut** field — the global hotkey, editable.
- **Clean the transcript with a model** — when on, the raw transcript goes through the cleanup pass before it is pasted.
- **Paste the text into the focused window** — when off, the result stays in WordArc for you to copy manually.
- **Lower background audio while dictating** — when on, the speaker/headphone volume drops while you record (adjustable `Reduction`, 80% by default) and returns as soon as recording ends. Playback keeps playing. It stays off while a meeting records.
- `Latest dictation` — the final text; `History` keeps previous dictations (`Store dictation history on this computer`, off by default).
- `Copy`, `Delete selected`, `Clear history`, `Reload`. `Dictation settings` opens the contextual drawer for recording limits, output behaviour, and translation options; `Save` writes changes.

**Why two steps.** Recording and transcription are separate: the recording finishes first, then transcription runs, then cleanup runs. If cleanup fails you still have the raw transcript — WordArc never discards the transcription because the polish step broke.

### 2. Meeting

![Meeting](./docs/screenshots/02-meeting.png)

Records both sides of a call without asking anyone to share their screen.

- `Start recording` — start/stop the meeting recording.
- **Microphone** — `Same as dictation`, or a specific device.
- **Meeting audio source** — `Current output` captures what you hear through WASAPI loopback, so the other participants are recorded even on headphones.
- **Who is talking** — speaker labels for you and the other side, one name per line.
- `Minutes` — one entry per recording, timestamped (`No meetings yet.` until the first one).
- `Copy`, `Write it up`, `Open the folder`, `Open recording`, `Delete selected`, `Reload`. `Meeting settings` opens the contextual drawer for max length, audio retention, minutes model, and minutes instructions.

**Audio handling.** The recording is written to `%LOCALAPPDATA%\WordArc\meetings\` and deleted after a successful transcription by default. If transcription fails, the audio stays so you can retry — nothing is silently thrown away.

### 3. Audio file

![Audio file](./docs/screenshots/03-audio-file.png)

Transcribe an existing recording instead of a live one.

- `Choose file…` — pick the audio or video file; the picker always opens in the recordings folder. Or drag and drop one file onto the page — the drop area accepts a single local audio or video file.
- `Audio file settings` opens the drawer for **Add timestamps** and **Run the cleanup model afterwards** with subtitle-specific rules.
- `Transcribe`, `Stop` — the stop is cooperative; a partial transcript is kept.
- `Copy`, `Save as .txt`, `Save as .srt` — subtitle export uses the timestamps.
- Recovery — an interrupted or cancelled dictation keeps its audio; the notification card's `Transcribe recording` action sends that recording straight to this tab.

Long files stream: the progress bar advances and the partial text appears while the file is still being processed, so you can stop early if the first minutes are wrong.

### 4. Speak

![Speak](./docs/screenshots/04-speak.png)

Text-to-speech, in the same window.

- **Text to read** — paste or type anything, or queue text/PDF files under `Files`.
- Format (`opus`, `mp3`, `wav`), playback speed, autoplay, and read/stop shortcuts live in `Speak settings`.
- `Read aloud`, `Stop`, `Save audio…` — writes the rendered speech to a file.

The voice models are vendored into the build, so this tab works offline.

### 5. Audio recording

![Audio recording](./docs/screenshots/10-audio-recording.png)

Record microphone, system audio, or both directly to a file.

- **Source** — `Microphone`, `System audio`, or `Microphone and system` (mixed stereo).
- **Format** — `WAV`, `MP3`, or `OPUS` (encoded through the bundled ffmpeg).
- `Start recording`, `Pause` / `Resume`, and `Cancel` — live elapsed counter and system tray controls.
- `Recordings` — list of saved captures with `Open`, `Transcribe` (sends the recording straight to the Audio file tab), `Open the folder`, `Delete selected`, and `Reload`.
- `Audio recording settings` opens the drawer for the save folder and optional global shortcut.

### 6. Screen recording

![Screen recording](./docs/screenshots/11-screen-recording.png)

Capture screen video with optional system audio and microphone mixing.

- **Capture mode** — `Single screen`, `Dual screen` (`Side by side`, `Separate files`, or `Picture in picture`), `Window`, `Browser tab` (with optional `Crop browser toolbar (page only)`), or `Custom area`.
- **Recording** — `Start recording`, `Pause` / `Resume`, `Cancel`, `Include system audio`, `Include microphone`, and `Frame rate` (`24`, `30`, or `60 FPS`).
- Audio and screen recording share the dictation indicator corner (bottom left by default). Drag either timer during recording, or change **Indicator corner** for future recordings. Both bars provide pause/resume, stop, and cancel controls, request exclusion from screen capture, and the audio bar includes a live level meter.
- Saved-file notifications (audio, screen recording, screenshots, read aloud, and written-up meetings) share a unified card with duration/dimensions/size metadata and three standard actions: **Open the folder**, **Open content**, and **Delete** (moves files to the Windows Recycle Bin). Separate video streams get individual cards.
- `Recordings` — list of saved captures with `Open`, `Transcribe` (sends the video straight to the Audio file tab), `Export GIF`, `Compress MP4`, `Open the folder`, `Delete selected`, and `Reload`.
- `Screen recording settings` opens the drawer for container format (`MP4`, `MKV`, `WEBM`), cursor visibility, optional 3-second countdown before recording, save folder, and optional global shortcut.

### 7. Screenshot

![Screenshot](./docs/screenshots/05-screenshot.png)

Capture and reuse what is on screen.

- `Select area…` — the same action as the global `Ctrl+Alt+S`.
- `Record area as video` — select a region and jump straight into custom-area screen recording.
- `Convert to audio and read` — OCR the capture and speak the text.
- `Capture this screen`, `Capture active window`, and **Specific screen or window** (`Target type`: `Open window` or `Screen`, `Reload`, `Capture selected`).
- **Save all screens shortcut** (`Alt+Pause` by default) combines all displays into one image, saves it to the screenshot folder, and copies it to the clipboard. The tray menu also offers `Save all screens instantly`.
- `Screenshots` — list of recent captures with `Open`, `Copy`, `Read text (OCR)`, `Translate`, `Open the folder`, `Delete selected`, and `Reload`.
- `Screenshot settings` opens the drawer for **Save folder** and **Image format** (`PNG`, `JPEG`, `JPEG XL (.jxl)`).

OCR runs locally. For translation, WordArc sends the recognized text to Gemini and keeps the image on your computer. Read-aloud uses local OCR.

### 8. Text selection toolbar

Select text in any application and a small toolbar appears next to it: copy, translate to Turkish, explain, summarise, speak. Copy works offline. **Speak** reads the selection locally at your saved speed without changing the clipboard. For both screenshots and selected text, the bottom-right **Translating…** card changes in place to a scrollable result. Choose **Copy** to put the result on the clipboard or **Close** to dismiss it. Password fields and empty selections are skipped quietly, and the toolbar never steals focus from the application you selected in. Enable it under Settings → Application → `Show quick actions when I select text` (off by default).

### 9. Settings

![Settings](./docs/screenshots/06-settings.png)

At startup WordArc checks for a newer GitHub release in the background. A compact card reports the result in the active WordArc window or at the bottom right of the desktop. In the installed app, choose **Download and install** directly on the card to follow download progress or cancel before setup starts. WordArc verifies the file size and SHA-256 checksum before launching setup.

![Update download progress and cancel action](./docs/screenshots/14-update-download.png)

You can also review the update in Settings. Source runs link to the release page.

Five shared sections under **Settings** (tool-specific options live in each tool's contextual settings drawer):

**Audio and models**
- **Where it runs** — `Batch Transcription (Gemini)`, `Instant Transcription (Gemini)` or `Local (this computer)`.
- **Live model** — switch between `Gemini Transcribe Live 1` and `Gemini 3.5 Transcribe Live`.
- **Cloud model** — the transcription model, with `Fetch model list`.
- **Transcript cleanup** — one polish pass shared by dictation, meeting and audio files: model, `Fetch model list`, `Thinking` (`Model's own default`, or forced on/off).

**Text and terms** — cleanup rules and custom vocabulary (`Names and terms`), so names and jargon survive transcription.

**API keys** — stored in Windows Credential Manager under `WordArc/GeminiApiKey`, never in `config.json`. Usage counters (`Used today`, `All time`), an inline `Add API` / `Edit` form with show/hide toggle, test, reorder and one slot per row.

![API keys](./docs/screenshots/09-api-keys.png)

**Shortcuts** — edit global shortcuts directly in the grouped list or in each tool's settings. Both fields update together. Click `Save` to apply the changes.

![Global shortcuts in WordArc settings](./docs/screenshots/13-shortcuts.png)

**Application** — theme, interface language (13 languages, English default), startup behaviour, tray behaviour, and the text selection bar.

Boolean options are rounded toggle switches with hover, focus and disabled states drawn for both themes.

`Save` writes the settings. Changes that affect a running recording take effect on the next one, never mid-recording.

### 10. Dark theme

![Dark theme — dictation](./docs/screenshots/07-dictation-dark.png)

![Dark theme — meeting](./docs/screenshots/08-meeting-dark.png)

![Dark theme — screen recording](./docs/screenshots/12-screen-recording-dark.png)

Dark, light or `System` (follows the Windows setting). Every panel, table, status colour and disabled state is drawn for both themes; the layout does not shift when you switch.

### 11. Voice notes

![Voice notes](./docs/screenshots/15-notes.png)

![Voice notes, dark theme](./docs/screenshots/16-notes-dark.png)

The first page in the left rail. Record a thought anywhere — the same global shortcut toggles a note on and off — and WordArc transcribes it, then a dedicated cleanup prompt turns the raw transcript into a titled, readable note with tags. The raw transcript stays one toggle away, so nothing the model rewrote is ever lost.

- **Note list** — pinned notes first, then newest. Filter by `All`, `Pinned`, `Done`, or `Archived`; the search box matches titles, bodies, and tags.
- **Editor** — title, tags, and body edit in place and save automatically. `Raw transcript` shows the unprocessed recording text. `Copy` copies the note; `Read aloud` speaks it.
- **Record again** — `Reprocess` reruns the cleanup pass on the raw transcript; `New note` starts a blank note with the editor focused.
- **Sort out** — `Pin`, `Done`, and `Archive` are one click each on the selected note; `Delete` moves it to a brief undo window before it is gone for good.
- **Export** — the current note or the whole archive as Markdown, plus a JSON backup you can restore from.
- **Voice notes settings** — speech engine (local or Gemini Live), model, language, cleanup prompt, recording limits, and an optional global shortcut, yours to assign instead of hunting for the Notes page.

Notes are stored on this computer only, with a rolling daily backup. Nothing leaves the machine except the transcription and cleanup calls you configure, same as dictation.

---

## Install

1. Download `WordArc-<version>.exe` from [Releases](https://github.com/zeitgeist-c/WordArc/releases/latest).
2. Run it. It installs to `Program Files\WordArc` with an administrator prompt; the installer is roughly 320 MB.
3. Settings opens on first launch. Enter your Gemini API key, or select a local model.
4. Press `Ctrl+Space`, talk, press again.

If a release also provides `WordArc-<version>-portable.zip`, extract it into a writable folder and run `WordArc.exe`. Keep `WordArc.portable` beside the executable. Settings, recordings, and downloaded models stay in the portable folder's `data/`. To update, close WordArc and replace its program files without replacing `data/`. Portable mode does not register Windows startup or check for updates automatically. Checking manually opens the release page. Gemini keys use a separate Windows Credential Manager entry and do not travel with the folder.

GPU support is downloaded on demand — the base installer does not carry CUDA libraries. On an NVIDIA card WordArc fetches the CUDA runtime the first time you select a GPU device; on AMD it uses the bundled whisper.cpp Vulkan engine with a separate GGML model download. Previously downloaded CPU or CUDA weights stay on disk and keep working.

## Command line

```powershell
python wordarc.py             # open Settings, keep the tray service running
python wordarc.py background  # run in the background (Windows startup)
python wordarc.py toggle      # start / stop recording
python wordarc.py cancel      # discard the current recording
python wordarc.py meeting     # start / end a meeting recording
python wordarc.py settings    # open the settings window
python wordarc.py quit        # shut the application down
```

A single instance is enforced through local IPC: running `toggle` while WordArc is already open reaches the running process instead of starting a second one.

## Build from source

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-lock.txt -r requirements-dev.txt
python wordarc.py
```

Checks and packaging:

```powershell
.\check.ps1
.\build.ps1
```

`check.ps1` runs pytest, `compileall`, an import check over every module, and Inno installer marker verification. `build.ps1` verifies the pinned FFmpeg binary, runs the tests, audits dependencies, emits `sbom.json`, renders the deterministic icon, vendors the TTS weights, embeds the on-demand CUDA runtime pins (use `-CpuOnly` to omit CUDA pins), and produces both the Inno installer (`WordArc-<version>.exe`) and the independently verified portable archive (`WordArc-<version>-portable.zip`) from the same frozen executable.

## Speech engines

| Engine | Where it runs | Notes |
|---|---|---|
| **Gemini batch / instant** | cloud | needs an API key; batch types up a finished recording, instant streams it live |
| **faster-whisper (CPU)** | local | default local path, no GPU needed |
| **TinyASR (Turkish only)** | local | built into the installer (~38 MB), no download, Turkish speech only |
| **faster-whisper (CUDA)** | local GPU | downloaded on demand, NVIDIA only |
| **whisper.cpp Vulkan** | local GPU | AMD path since 0.6.9, separate GGML model |

`Automatic` picks CUDA, then Vulkan, then CPU. If a GPU engine fails mid-recording, an automatic run retries the same audio on CPU; an explicit AMD/NVIDIA choice asks for consent first. Audio never leaves the machine in the local paths.

## Data and privacy

- Settings: `%APPDATA%\WordArc\config.json`
- Recordings, meetings, audio/screen captures, diagnostics, downloaded models: `%LOCALAPPDATA%\WordArc\` — speech models under `whisper`, GPU runtime under `cuda`, audio captures under `audio_recordings`, screen captures under `screen_recordings`. The installer and uninstaller never touch these.
- Gemini key: Windows Credential Manager, `WordArc/GeminiApiKey`.
- History is **off** by default. When enabled it is plain local text files.
- Successful meeting audio is deleted by default.
- No telemetry. The only network calls are the model list, the transcription request when you choose a cloud engine, and update checks.

## Project structure

```text
wordarc.py                 tray app, CLI, single-instance IPC
worker.py                  dictation pipeline
meeting.py                 meeting pipeline
notes.py                   quick voice notes: storage, parser, cleanup pipeline
audio.py, audio_capture.py microphone and WASAPI loopback capture
audio_recorder.py          standalone audio recorder (WAV/MP3/Opus)
screen_recorder.py         multi-mode screen recorder and floating HUD
window_targets.py          monitor, window, and browser tab enumeration
settings_ui.py             grouped navigation window and contextual settings drawers
screenshot_capture.py      region, window, and screen capture, local preview
screenshot_editor.py       in-place screenshot annotation and export
selection_bar.py           global text selection toolbar
notifications.py           desktop cards and translation results
hotkey.py                  global hotkeys
api.py                     Gemini client and cleanup pass
filetranscribe.py          audio-file transcription
job_progress.py            shared progress snapshots for long transcription and speech jobs
livespeech.py, tts_ema.py  Gemini Live streaming and offline Turkish text-to-speech
engine_discovery.py        local model discovery and selection
cuda_*.py, cuda_libs.py    CUDA detection, recovery and DLL staging
vulkan_*.py                whisper.cpp Vulkan discovery and execution
brand.py, theme.py, i18n.py  identity, theming, 13-language strings
assets/brand               canonical SVG sources and icon build
tools/                     packaging, verification and screenshot harnesses
tests/                     pytest suite
```

## Troubleshooting

- **`Ctrl+Space` does nothing** — another application owns the hotkey. Change it in the Dictation tab, or free it, then `python wordarc.py restart`.
- **Meeting has no other-side audio** — loopback capture needs an active output device. Check the Windows sound settings and that the meeting audio source is `Current output`.
- **Key rejected** — re-enter it in Settings; it is stored only in Credential Manager, so a Windows profile reset removes it.
- **GPU engine fails late** — an automatic run retries on CPU; an explicit GPU choice asks before falling back. A Vulkan-free CPU payload can use already downloaded GGML weights without another download.
- **Cleanup returns empty text** — an empty cleanup result is never pasted and never counted as success; the raw transcript is kept.

## License

GPL-3.0. The original Linux project was created by [yusufipk](https://github.com/yusufipk/dikte).
