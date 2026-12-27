# Voice, control and memory

## What happens when you speak

Select **Listen** once. Kite opens the microphone at its native rate, follows the active application and keeps a short buffer so it can include the beginning of a phrase. On multichannel laptop arrays it chooses a channel with usable signal. Speech detection runs on 16 kHz mono audio. If the input stream overflows, Kite discards the incomplete turn.

The Windows audio library is initialized before the capture and playback threads start. Each worker also sets up its own Windows audio context. This prevents a startup failure seen when the playback worker loaded the library before the microphone worker. The earlier version could open an input and still fail when it started the stream with PortAudio error `-9999`.

Kite waits for input frames before showing the live meter. It can retry another channel arrangement on the same microphone. A compatibility fallback requires a single matching device name and channel count. If an explicitly selected microphone is disconnected, Kite asks you to choose an input.

While the microphone is on, a local recognition worker can show partial words on a supported GPU. Only final transcripts reach the action worker. The default pause is approximately 670 ms. In a noisy room, select a longer pause or hold **F9** through the whole instruction, then release it. If another program owns F9, hands-free listening is still available. A new speech turn can interrupt Kite’s spoken reply.

The recognizer uses English, app-specific terms and the optional names you enter in **Settings → Voice**. For short uncertain requests it can decode the same sound again with different hints. A recovery that proposes a different action needs review. A partial transcript, an unclear “yes” or the words “let’s go there” cannot authorize a click. List any unusual names in Settings without adding private information.

For a quick voice check, say **Can you hear me?** and look at the words next to **Heard**. The waveform shows microphone activity. Use **Edit** to change a transcript, or try typing the same request to separate a recognition problem from an app-control problem. If the meter stays flat, look under Windows **Settings → Privacy & security → Microphone** and select the input device in Kite. Loud playback can be mistaken for a command. Echo filtering is best effort.

## How actions work

- **Codex.** Windows can give the desktop app the window title and executable name ChatGPT. Kite checks its package identity and targets the accessible ProseMirror text box. A request with no message asks for a second utterance. The reply is bound to the window, editor and existing text, and expires after 35 seconds. The write path verifies focus and text, avoids the clipboard, refuses control characters and never adds a send keystroke. Existing text is preserved when a safe append is available.
- **Chrome.** The selected browser-owned tab has an accessibility identity and a child close button. Kite rechecks the selected tab, title and tab set before invoking it. Only an explicitly requested, verified blank tab can close directly. A nonblank tab or an ambiguous reading like “bar” requires confirmation. The last tab stays open. A changed tab or an unsaved-work prompt stops the sequence.
- **Pointing.** The blue cursor is a click-through overlay. The default action uses the target’s Windows accessibility pattern. The reviewed system pointer is useful for some custom controls. It moves the real cursor and may be blocked by other windows. The live app preview is optional. Selecting a spot in it requests a reviewed click.
- **Screen questions.** A question takes one picture of the current monitor, or of the pinned app. Windows OCR and the optional local model can also assist with hard-to-locate controls. Visual guesses require review. The language model has no direct input tools. Use **F8** to discard pending instructions, release model workers and turn off preview and audio.

## Measurements from one Windows GPU laptop

Kite adds the current Windows working sets of the UI, audio worker and vision server. Click **On device** to see each process. These figures exclude GPU memory. The working set can include shared pages, and it changes as Windows reclaims memory.

| Test state | Approximate RAM |
| --- | ---: |
| New panel, models unloaded | 80–90 MiB |
| Voice active before the first spoken reply | 880–900 MiB |
| Recognition and local speech synthesis active | 1.05 GiB |
| Voice and a warm local vision model | 2.35 GiB |
| After Stop | 85 MiB |

These are sample readings after initialization. The speech worker briefly approached 2 GiB while loading the model. A CPU-only machine, a different graphics card, the live preview and the current app can change these results. The vision server in this run contributed about 1,328 MiB. The default unload delay is 40 seconds after the last request. Choose **Unload after each answer** for a lower working set between questions, at the cost of a slower next answer.

In a separate same-device speech comparison, medium.en used about 786 MiB of system RAM and Whisper Large v3 Turbo about 784 MiB. The observed changes in available video memory were about 1,091 MiB and 1,347 MiB respectively. Background activity can affect GPU measurements. Turning off spoken replies saves synthesis resources. It does not unload the recognizer while the mic is on.

In the generated four-channel test, the first pass reached the intended command or abstention on 47 of 48 examples. A quiet full-screen phrase was recovered as an alternate transcript for review. A separate three-turn synthetic stream produced a final transcript in roughly 0.2 seconds after the speech detector finished each turn. This excludes the pause, model startup and action time. Your own recognition rate can differ. No personal voice recording is included.

## Components and references

- [Whisper Large v3 Turbo](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo), [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and [Silero VAD](https://github.com/snakers4/silero-vad) process speech.
- [Piper](https://github.com/OHF-Voice/piper1-gpl) and [Lessac](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium) provide optional replies. Windows speech and text-only replies are also available.
- [Qwen3.5 4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) runs through [llama.cpp](https://github.com/ggml-org/llama.cpp) for on-demand visual assistance. The server listens on a random loopback port with a fresh credential. The installer downloads these components separately. Each dependency and model has its own terms.
- The small companion and voice controls draw on the interaction ideas in [HeyClicky](https://www.heyclicky.com/for-windows), the [public Clicky project](https://github.com/farzaa/clicky) and [Glide](https://github.com/shujanshaikh/glide). [OpenAI describes Skydive](https://openai.com/index/meet-skydive/) as continuously streaming video and voice into a model. Kite uses local speech turns, native Windows controls and on-demand screen analysis. It is independently developed and does not have the full capabilities of those products.
