# ADR-032 — Stop keeps recording 300 ms, then drains the device

2026-12-15 · Owner report: last words lost when Stop is pressed right after speaking.

`Recorder.stop` used to stop the `AudioRecord` at once. Speech still in the microphone pipeline, and
anything the reader had not yet read from the 1 s device buffer, never reached the take. Now Stop keeps
reading for 300 ms (`STOP_TAIL_MS`), then reads without blocking until the device buffer is empty
(bounded by its size), then stops. Cancel does not wait. If the reader does not finish within 300 ms +
500 ms, Stop falls back to stopping at once.

## Evidence

- Laptop replay, Parakeet v3 int8, modified beam search, sherpa-onnx 1.13.8, its `test_wavs` (en, de,
  fr, es): cutting the audio at the VAD's speech end, or up to 150 ms before it, still gave the last
  word in every clip. So the recognizer does not drop words at an abrupt end; the lost words are audio
  that was never captured.
- `StopTailTest` (clocked fake microphone): with no tail, 120 ms device latency and Stop 50 ms after
  the last word lost 1120 of 32000 speech samples; a 700 ms reader stall over Stop lost 3200. With the
  tail and drain both keep every sample.

## Considered options

- **Pad the last chunk with silence.** Rejected: the replay showed no gain; it cannot restore audio
  that was not captured.
- **Read after `AudioRecord.stop()`.** Rejected: whether buffered data stays readable after stop is not
  documented.

## Consequences

- The Stop wait grows by up to 300 ms. Shorten `STOP_TAIL_MS` only with phone evidence.
- Up to 300 ms of sound after Stop lands in the take; it is mostly silence and the model ignores it.
