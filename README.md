# Kite Live

Kite Live is a Windows desktop companion that listens for spoken English, reads a window you choose, and operates its controls. It runs on your PC. It is an independent prototype and has no affiliation with OpenAI.

## Get started

1. Install 64-bit Python 3.11 on Windows 11. Download or clone this repository and open the folder.
2. Run **Setup.cmd** once. It sets up a virtual environment and downloads the inference runtime and models from pinned releases. Allow several GB of downloads. Close Kite before repeating setup.
3. Run **Kite.cmd**. Click **Listen** once and wait for the listening indicator. Say **Open Calculator**. After it connects, say **Calculate seven plus five**. Leave a short pause between requests.
4. Press **F8** to end the session. Click **Listen** to resume. No microphone or screen recording starts on launch.

Typed commands work without a microphone. The app uses English speech recognition and Windows audio devices. On a machine without a supported NVIDIA GPU, setup can use `Setup.cmd --device cpu`. Local AI can be considerably slower on CPU.

## Try these commands

| Say or type | What happens |
| --- | --- |
| Open Calculator | Open the app or connect to a single matching window |
| Click seven then click plus then click five then click equals | Activate the four named controls |
| Show numbers | Display numbers over accessible controls in the preview |
| Click number three | Choose a numbered control |
| Click Search and type "winter" | Focus the named field and append the requested text where supported |
| Scroll down | Scroll a supported area in the selected app |
| What do you see? | Ask the local vision model about the current view |
| Mini mode | Collapse Kite to a floating companion. Click the character to restore the panel |
| Stop listening | Release the microphone |
| Stop | End the session |

## How control works

**Kite pointer** uses Windows UI Automation. When the target exposes a suitable control, Kite can activate it without moving the system cursor. An app can still take keyboard focus or change windows in response. Independent text entry appends to a supported field. It cannot reliably click every game, custom canvas, browser surface or privileged app.

**System mouse** explicitly enables real mouse and keyboard input for a reviewed plan. Keep the target visible, confirm the locations and text, and stay at the computer. Moving the mouse during a pointer movement or switching away stops that action. **F8** stops pending work. It cannot undo completed actions.

Kite checks for explicit commands before using OCR or Qwen. Visual plans require review. Use the settings panel to review every plan. Avoid sensitive windows, payments, password fields, terminals, messages and destructive operations. Speech and visual models can misunderstand instructions. Visible changes do not prove that a whole task succeeded.

## Privacy and resources

Setup needs the internet. At runtime the model server binds to the loopback address with a fresh session credential and no built-in tools. The app processes preview frames and audio in memory. Preferences and downloaded files stay in the ignored `.runtime` directory. Other applications can save or transmit what you type into them.

The RAM display adds resident memory for Kite and its local model processes. It excludes GPU memory. Vision starts on demand and can unload after each response. With speakers, Kite compares incoming sound with its own recent playback to filter echo. The microphone stays active across turns. If the room is noisy or the voice talks over you, try headphones, increase the pause setting, or mute spoken replies.

## Components

- [llama.cpp](https://github.com/ggml-org/llama.cpp) and [Qwen3.5 4B GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) handle visual reasoning.
- [Whisper medium.en](https://huggingface.co/Systran/faster-whisper-medium.en) and Silero VAD handle English speech. [OpenAI's Whisper code and weights](https://github.com/openai/whisper#license) and [SYSTRAN's faster-whisper implementation](https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE) are MIT licensed. Kite runs speech recognition locally.
- [Piper](https://github.com/OHF-Voice/piper1-gpl) and the [Lessac English voice](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium) speak replies.
- PySide6 draws the Windows UI and companion. Windows UI Automation and local OCR identify controls.

Third-party components and voices have separate terms. Review those terms before redistribution or commercial use. This source checkout contains no model weights.

## Development

Install `requirements-dev.txt` in the same environment and run `python -m pytest -q` from the project root. Model and desktop tests require a local Windows session. Keep test audio, screenshots and user settings out of commits.
