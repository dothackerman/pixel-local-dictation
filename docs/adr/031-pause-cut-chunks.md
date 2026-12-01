# ADR-031 — Contiguous chunks cut at pauses

2026-12-01 · Retroactive: decided 2026-10-10 in commit `2ce93bf` (app 0.2.2). Recorded during the #73
comment cleanup, where it was kept only in `PauseChunker`'s comment.

A take is cut into contiguous chunks at pauses (`PauseChunker`, twin `Chunker` in
`tools/experiments/pipeline.py`). Every sample is decoded: a chunk ends 0.4 s after speech ended once it
is at least 20 s long, and Stop flushes the rest. The VAD only places the cuts and marks chunks that hold
no speech.

## Considered options

- **Decode only the VAD's speech segments** (app 0.2.1). Rejected because it lost words at segment
  starts on the six benchmark takes of 2026-10-10. Same audio, 0.2.1 on the phone vs 0.2.2 cutting
  replayed on the laptop: English 35/506 → 20/506 errors, German 40/468 → 43/468. So the gain was
  English only, although the commit claims both languages. Source: `docs/evaluation/results.md` at
  `7319ccd~1`.
- **Decode the whole take at Stop.** Rejected earlier because it gives no preview and the Stop wait
  grows with the take's length.

## Consequences

- The first chunk closes about 20 s into a take (ADR-015: Cohere's first chunk closed ~21.7 s after capture). Most of the
  Stop wait is the last chunk.
- Nothing records why the minimum is 20 s rather than a shorter length. Measure before shortening it.
- Whisper variants also need a hard cut (`max_chunk_s` ≤ 28, enforced in `Variant`), because that
  runtime drops audio beyond 30 s.
