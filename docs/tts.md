# Desktop speech output

Open **Settings → General → Text to speech (TTS)**. Voice output is off by default on new profiles. Selecting a voice and previewing it does not save settings.

- **Windows voices** synthesize offline using the installed System.Speech voices. Pocket TTS remains an optional English runtime.
- **Local Piper voices** can be downloaded explicitly, cancelled, and used offline. Lessac (US English, 21 MB) is a pinned INT8 archive from the [official sherpa-onnx model release](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models). The app verifies exact archive SHA-256 and size before unpacking; no models are downloaded on startup. See the [Lessac model card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/lessac/medium/MODEL_CARD) for original dataset and reuse terms.
- **Edge online** uses the unofficial [edge-tts client](https://github.com/rany2/edge-tts) to request Microsoft speech output. Only the text to be spoken is sent. Opening this page and previewing offline voices make no requests to Microsoft. Edge previews require the consent checkbox; saving an Edge voice, consent, and caption playback enables online caption synthesis. It is not an offline model download.

Developer runtime: install the optional project extras `opensky[local-tts,edge-tts]` in the app environment. Edge additionally requires FFmpeg on PATH. Project tests mock Microsoft requests. Do not assume availability or ongoing service access for the unofficial Edge client.
