# From a spoken request to a verified action

If Kite shows the right words but does nothing, the microphone did its job. In one failure the transcript was “Come on, open Google Chrome.” A check for an action at the beginning of the sentence rejected it. Another issue was that an installed YouTube web app and a normal Chrome window both ran as `chrome.exe`.

Kite now strips conversational lead-ins at the start, preserves quoted text, and recognizes the browser before it tries to find controls in the current window. It looks for a regular browser by process and window identity, restores it when minimized, and waits for Windows to confirm the foreground change. If no browser window exists, it opens one from a fixed installation path. Speech is never interpolated into an executable command line.

## Design references

| Area | Public implementation | How Kite handles it |
| --- | --- | --- |
| Capture | [Clicky’s dictation manager](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/BuddyDictationManager.swift) distinguishes keyboard and microphone-button sessions. [Glide starts recording while recognition initializes](https://github.com/shujanshaikh/glide/blob/b2914f19b758b63927fcd6430fcffddeed6f171e/apps/macos/Glide/BuddyDictationManager.swift#L520-L560). | Listen opens the native device while the model loads. Silero detects pauses. Holding F9 keeps a single request together through pauses. |
| Vocabulary | [Clicky](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/BuddyDictationManager.swift#L652-L684) and [Glide](https://github.com/shujanshaikh/glide/blob/b2914f19b758b63927fcd6430fcffddeed6f171e/apps/macos/Glide/BuddyDictationManager.swift#L676-L705) combine built-in terms with contextual terms. [HeyClicky’s release notes](https://www.heyclicky.com/changelog) describe custom words. | Whisper receives a bounded list of vocabulary hints from the active app category and words in settings. Window titles and document text are excluded from these hints. |
| End of speech | [Glide’s streaming provider](https://github.com/shujanshaikh/glide/blob/b2914f19b758b63927fcd6430fcffddeed6f171e/apps/macos/Glide/AssemblyAIStreamingTranscriptionProvider.swift#L178-L208) explicitly ends a turn. It [collects transcript segments and guards against duplicate delivery](https://github.com/shujanshaikh/glide/blob/b2914f19b758b63927fcd6430fcffddeed6f171e/apps/macos/Glide/AssemblyAIStreamingTranscriptionProvider.swift#L265-L375). | Partials are display-only. The local decoder prioritizes complete turns. A short unfinished request can join the next segment. A second interpretation requires the user to choose it. |
| Reasoning and action | [Public Clicky](https://github.com/farzaa/clicky#architecture) combines speech and screenshots for a streamed answer with pointing instructions. [Glide](https://github.com/shujanshaikh/glide#architecture) also routes requests to connected services. | Kite uses Windows app controls first. OCR and local Qwen handle harder visual requests. Unclear speech cannot trigger arbitrary model-selected clicks. |
| Privacy and cost | The [public Clicky repo](https://github.com/farzaa/clicky) predates the current product. [HeyClicky lists its service providers](https://www.heyclicky.com/privacy-policy). Glide offers [AssemblyAI and Apple Speech providers](https://github.com/shujanshaikh/glide/blob/b2914f19b758b63927fcd6430fcffddeed6f171e/apps/macos/Glide/BuddyTranscriptionProvider.swift). | No external speech API, login or subscription is required. Downloaded weights run on the PC. |

These are design references. The public repositories do not establish the internals of the current commercial HeyClicky application.

## Using voice

- Click **Listen** once for hands-free English commands. When F9 is available, hold it through a longer request and release it to finish.
- For a noisy room, choose **Settings → While listening → Hold F9 only**. Start Listen and hold F9 while speaking. The input device stays open during that session, but speech outside a held turn is not decoded.
- Use **Custom words** for names you say frequently. Enter them separated by commas. These hints are stored in local preferences. Avoid private words or secrets.
- **Edit words** lets you adjust the most recent transcript without replacing an unsent draft. A proposed alternative never runs on its own.
- Press **F8** to stop the session. If another app owns F9, hands-free mode remains available.

## Local comparison

One informal run used the same 72 recordings from [PolyAI’s MINDS-14](https://huggingface.co/datasets/PolyAI/minds14) (CC BY 4.0), 24 each from en-AU, en-GB and en-US. A fixed seed of 1921 selected clips lasting 1–10 seconds with at least three words. The two models ran sequentially in English on an RTX 4070 laptop GPU with int8/float16 inference. Timings exclude cold start, speech capture, waiting for pauses and action execution.

| Recognizer | Median decode time | Word edits vs supplied transcripts | Approximate GPU allocation |
| --- | ---: | ---: | ---: |
| Whisper medium.en | 928 ms | 107 of 870 | 1,091 MiB |
| Whisper large-v3-turbo | 541 ms | 109 of 870 | 1,347 MiB |

The public clips are general spoken requests, not recordings of the user or a controlled test of desktop commands. Word edits use lowercased English words with punctuation removed. Both the references and model outputs can contain formatting differences. This run supports a speed advantage for Turbo. It does not demonstrate a general improvement in transcription accuracy.

A separate synthetic test ran 16 utterances in three conditions, including quiet and noisy versions. The expected action or deliberate no-action matched in 47 of 48 cases with Turbo and 46 of 48 with medium.en. One quiet “Exit full screen” phrase was still misheard. The app offers correction rather than guessing. Actual results depend on microphone placement, pronunciation, room noise and machine load.
