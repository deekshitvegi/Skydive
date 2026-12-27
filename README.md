# Kite Live

A local voice and keyboard assistant for Windows. Ask Kite to focus the Codex message box, type a draft, switch apps, or close one Chrome tab. It checks the result of those actions and leaves drafted messages unsent.

[**Watch the 14.5-second demo**](docs/postcard.mp4) · [Voice and memory notes](docs/voice.md) · [File a bug](https://github.com/deekshitvegi/Skydive/issues)

[![Kite writes an unsent note in the optional Postcard practice window](docs/postcard.png)](docs/postcard.mp4)

The demo uses typed requests and a separate practice app, with captions and no audio. Both windows are captured independently. The blue pointer shows the control Kite targets through Windows UI Automation. Your mouse stays available.

## Run on Windows

1. Install 64-bit Python 3.11 on Windows 11. Download or clone the repository into a writable folder.
2. Run **Setup.cmd** once. Allow several gigabytes for the models, Windows runtime and Python packages. The full installation used about 8–9 GiB on the test PC. Existing users should close Kite, pull the latest version and run Setup again.
3. Run **Kite.cmd**. Try typing **Open Calculator**. Kite follows the active app automatically. Selecting a window is optional.
4. Click **Listen** once to start English speech recognition. Leave a short pause between requests. The first start loads the local model and can take several seconds. Press **F8** to stop listening, preview, pending actions and model workers.

Setup downloads public dependencies and verifies the model and inference archives against the hashes in [tools/files.json](tools/files.json). Running the assistant requires no API key or paid subscription. It can run locally after setup. An NVIDIA GPU is recommended for speech and vision. CPU inference can take longer.

For a smaller installation without screen questions, run the following in PowerShell from the project folder. Add `--device cpu` to skip CUDA packages. You can rerun full setup later to add vision.

```powershell
.\Setup.cmd --no-vision
```

## Start with a safe test

**Practice.cmd** opens a blank Postcard window. It is optional and never launches automatically. With Postcard active, say or type **Click Dusk**, **Click Note and type See you at sunset!**, then **Click Sunset**. The note should appear in both the field and the card. The practice app has no send button, network calls or saved notes.

| Try saying | Expected behavior |
| --- | --- |
| Click the Codex text box | Focus the verified editor in the Windows Codex desktop app |
| Type hello from Kite in the Codex text box | Add the words to the draft and check the resulting text |
| Type in Codex | Focus the editor and ask for the next phrase. Say **cancel** to stop |
| Minimize Codex | Minimize the installed Codex app, even when Windows calls its process ChatGPT |
| Come on, open Google Chrome | Bring the browser forward or open a normal browser window |
| Close this current tab on Google Chrome | Close only the selected tab. Ask first for a nonempty tab or unclear speech. Leave the last tab open |
| Open a new tab / Previous tab | Use the browser tab strip |
| Exit full screen from YouTube | Look for the player's full-screen state and verify a change |
| Open Calculator then calculate seven plus five | Press calculator buttons and read the display |
| Show numbers | Label accessible controls in the preview. Say **click number three** to select one |
| What do you see? | Read a snapshot of the active monitor, or only the pinned window |

### Everyday controls

- **Mini** floats over other windows. Drag the character to move it and click the character to expand. Launch directly with `Kite.cmd --mini`. [Choose one of six companions](docs/companions.png) in Settings.
- **Following** tracks the active application. Click it to pin a specific app. The monitor icon opens a live preview. The preview starts off.
- **F9** keeps a phrase together across pauses while listening, if the hotkey is available. Settings also offers hold-only listening, custom vocabulary and a longer pause.
- For keyboard navigation, use **Press Tab**, **Press Home** or **Press Page Down**. Bare spoken key names cannot move focus.
- **Edit** moves a transcript into the command line for correction. Confirmations expire and a changed tab or field cancels the operation.
- **On device** shows current RAM by process. Turn replies off, unload vision after each question, or disable vision under Settings.
- **Review every action** adds a confirmation step. The optional system mouse can move the Windows pointer and requires approval. Keyboard focus can change even in Kite pointer mode.

<img src="docs/mini.png" width="130" alt="Mini mode with an animated companion, microphone and stop controls">

## Limits and privacy

This is an independent Windows project. Voice recognition and screen interpretation can be wrong. Kite supports a bounded set of actions, accessible controls and short sequences. It cannot operate every application or reason continuously about a video. A click receipt means Windows accepted the request. A verified draft means Kite read back the expected text.

Use an ordinary, non-elevated app with its controls visible. Avoid entering credentials, sensitive information or destructive instructions. An app can save or send the text entered into its fields independently. Background speech can trigger commands, so use F9-only mode or review mode around other people or loud media.

Kite keeps audio, screen images and command history in memory. Its own preferences and model files live under the ignored `.runtime` folder. Screen questions use a local model server on loopback. See [how the components work](docs/voice.md) for dependencies and measured resource usage.

## Development

After setup, install the test tools and run the isolated tests.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check kite_live tests tools
```

Use `--models` for generated English audio tests. Use `--desktop` to open a temporary Chrome profile and the Postcard test window. Desktop tests can change focus and should be run on an idle Windows session. They should never be pointed at a personal browser profile.

The default tests use simulated inputs. To diagnose a microphone startup problem on Windows, close Kite and run this optional check. It opens the default input, counts frames and tests Listen, Pause, resume and Stop. The app test replaces microphone samples with silence before recognition. Neither check saves audio.

```powershell
.\.venv\Scripts\python.exe -m pytest -qs --microphone --models tests/test_microphone_hardware.py
```

When reporting a problem, include the app, what you said, what Kite displayed and the result. Please leave out private recordings, credentials and screenshots containing personal information.
