# Kite Live

Kite Live is a Windows desktop companion. Say **“Open Calculator”**, then **“Calculate seven plus five.”** The blue pointer marks each button Kite activates without taking your mouse away. You can also type a request.

[Watch the 15-second demo](docs/kite-live.mp4) · [Voice setup and benchmarks](docs/voice.md) · [Report an issue](https://github.com/deekshitvegi/Skydive/issues)

![Kite Live showing the Windows Calculator result and current action panel](docs/kite-live.png)

This is an independent local prototype. It has no affiliation with OpenAI.

## Get started

1. Install 64-bit Python 3.11 on Windows 11. Download or clone this repository and open the folder.
2. Run **Setup.cmd** once. It sets up a virtual environment and downloads the inference runtime and models from pinned releases. Allow several GB of downloads. Close Kite before repeating setup.
3. Run **Kite.cmd**. Click **Listen** once. Leave a short pause between commands. The first transcription can take several seconds while Whisper loads.
4. **Follow screen** is the default. The preview follows the front app. A question like **“What do you see?”** sends a snapshot of the active display to the local model. **Pin window** limits the view to a chosen window.
5. Press **F8** to stop listening, screen capture and pending controls. **Pause mic** only stops speech input. Capture and the microphone start off.

Typed commands work without a microphone. The app uses English speech recognition and Windows audio devices. On a machine without a supported NVIDIA GPU, setup can use `Setup.cmd --device cpu`. Local AI can be considerably slower on CPU.

**Upgrading an earlier copy?** Close Kite, pull the latest changes and run **Setup.cmd** to download Whisper Large v3 Turbo. If only the earlier medium.en weights are installed, Kite can use them until you upgrade. Only one recognizer runs at a time.

## Try these commands

| Say or type | What happens |
| --- | --- |
| Open Calculator | Open the app or connect to a single matching window |
| Come on, open Google Chrome | Bring a normal browser window to the front, or launch Chrome if necessary. A standalone YouTube window does not count |
| Open Edge, Open Firefox, Open File Explorer | Launch or switch to the named app, if installed |
| Minimize Codex | Minimize the installed Codex desktop window and verify its Windows state |
| Restore Codex | Bring a minimized Codex window back |
| Minimize this window | Minimize the app Kite is following |
| Exit full screen from YouTube | Activate the player's exit control and verify the change |
| Can you hear me? | Check that Kite understood you, with no app selection |
| Follow screen | Switch between apps without picking a new window each time |
| Use window two | Select a window by its number in the app list |
| Click seven then click plus then click five then click equals | Activate the four named controls |
| Show numbers | Display numbers over accessible controls in the preview |
| Click number three | Choose a numbered control |
| Click Search and type "winter" | Focus the named field and append the requested text where supported |
| Scroll down | Scroll a supported area in the selected app |
| What do you see? | Ask about the active display, or the single pinned window |
| Mini mode | Collapse Kite to a floating companion. Click the character to restore the panel |
| Stop listening | Release the microphone |
| Stop | End the session |

## How control works

**Kite pointer** uses Windows UI Automation. When the target exposes a suitable control, Kite can activate it without moving the system cursor. An app can still take keyboard focus or change windows in response. Independent text entry appends to a supported field. It cannot reliably click every game, custom canvas, browser surface or privileged app.

**System mouse** explicitly enables real mouse and keyboard input for a reviewed plan. Keep the target visible, confirm the locations and text, and stay at the computer. Moving the mouse during a pointer movement or switching away stops that action. **F8** stops pending work. It cannot undo completed actions.

Kite checks for explicit commands before using OCR or Qwen. Visual plans require review. Use the settings panel to review every plan. Avoid sensitive windows, payments, password fields, terminals, messages and destructive operations. Speech and visual models can misunderstand instructions. Visible changes do not prove that a whole task succeeded.

Window commands take a direct route. Kite recognizes the Codex Windows package even when Windows labels its process ChatGPT. For a YouTube video, keep the video in the active tab of a visible browser window. Kite looks for the player's **Exit full screen** button. When the control is unavailable, it can send a single Escape to a verified full-screen browser in the foreground. It never uses a blind full-screen toggle.

When a phrase has no clear action, Kite asks for a repeat instead of choosing a link. **Review plan** means a proposed action has not run yet. Check the target and text before approving. If the proposal is wrong, say **Cancel**. Say **Minimize this window** if speech recognition has trouble with an app name.

The **Steady**, **Fast** and **Turbo** settings control the pace of input. The counter shows actions sent as clicks during the previous 60 seconds. Response time depends on the app and whether vision needs to load. A request for named controls can run without a model inference. Full-screen questions use snapshots, not continuous video inference.

## Privacy and resources

Setup needs the internet. At runtime the model server binds to the loopback address with a fresh session credential and no built-in tools. The app processes preview frames and audio in memory. Preferences and downloaded files stay in the ignored `.runtime` directory. Other applications can save or transmit what you type into them.

The RAM display adds resident memory for Kite and its local model processes. It excludes GPU memory. Vision starts on demand and can unload after each response. With speakers, Kite compares incoming sound with its own recent playback to filter echo. The microphone stays active across turns. If the room is noisy or the voice talks over you, try headphones, increase the pause setting, or mute spoken replies.

In settings, **Controls only** keeps Qwen unloaded while you use explicit commands. You can choose Kite's local voice, a Windows voice, or text responses. The microphone supports native multi-channel laptop arrays and mixes down to mono for recognition. The level meter and transcript show what was heard. Say **“Stop listening”** or use **F8** to end listening.

Hands-free listening is the default. While listening, you can also hold **F9** until you finish a phrase. Choose **Hold F9 only** for noisy rooms. Add vocabulary under **Custom words**. If Kite gets a word wrong, use **Edit words** to correct the transcript without saying the whole request again.

## Companions

Choose one in settings, then switch to **Mini**. Drag the character to move the pill, click it to open the panel, or hover for the full status. The characters were built in Blender with [a procedural rig](tools/plush.py). Their motion plays from small local texture sheets. Running Kite does not require Blender.

![Kite, Mochi, Maple, Bean, Pip and Biscuit](docs/mascots.png)

## Components

- [llama.cpp](https://github.com/ggml-org/llama.cpp) and [Qwen3.5 4B GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) handle visual reasoning.
- [Whisper Large v3 Turbo](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo) and Silero VAD handle English speech. [OpenAI's Whisper code and weights](https://github.com/openai/whisper#license) and [SYSTRAN's faster-whisper implementation](https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE) are MIT licensed. Kite runs speech recognition locally.
- [Piper](https://github.com/OHF-Voice/piper1-gpl) and the [Lessac English voice](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium) speak replies.
- PySide6 draws the Windows UI and companion. Windows UI Automation and local OCR identify controls.

Third-party components and voices have separate terms. Review those terms before redistribution or commercial use. This source checkout contains no model weights.

## Development

Install `requirements-dev.txt` in the same environment and run `python -m pytest -q` from the project root. For integration tests, use a Windows desktop session and run the following in PowerShell. It launches a disposable form and checks the actual events it receives.

```powershell
$env:KITE_TEST_DESKTOP = '1'
.\.venv\Scripts\python.exe -m pytest -q -s tests/test_desktop.py
```

To exercise the recognition path after setup, run the optional speech tests. These generate English phrases in memory, simulate a four-channel input and check the decoded actions. They never open a microphone or send input to another app.

```powershell
$env:KITE_TEST_SPEECH = '1'
.\.venv\Scripts\python.exe -m pytest -q tests/test_window_speech.py tests/test_launch_speech.py
```

Feedback is welcome. Include the app, an example command, what Kite heard and what happened. Remove personal information. Never attach private screenshots or recordings.
