# ADR-031 — Contiguous chunks cut at pauses

2026-12-01 · Retroactive: decided 2026-10-10 in commit `2ce93bf` (app 0.2.2). Recorded during the
comment cleanup, where it was kept only in `PauseChunker`'s comment.

A take is cut into contiguous chunks at pauses (`PauseChunker`, twin `Chunker` in
`tools/experiments/pipeline.py`). Every sample lands in a chunk. A chunk ends 0.4 s after speech ended,
once it is at least 20 s long, and Stop flushes the rest. The VAD places the cuts and marks chunks that
hold no speech. With `skip_silent_chunks`, which Candidate A turns on, those chunks are not decoded.

## Considered options

- **Decode only the VAD's speech segments** (app 0.2.1). Rejected because it lost words at segment
  starts on the six benchmark takes of 2026-10-10. Same audio, 0.2.1 on the phone vs 0.2.2 cutting
  replayed on the laptop: English 35/506 → 20/506 errors, German 40/468 → 43/468. So the gain was
  English only, although the commit claims both languages. Source: `docs/evaluation/results.md` at
  `7319ccd~1`.
- **Decode the whole take at Stop.** Rejected for two reasons:
  - It gives no preview, and the Stop wait grows with the take's length (`docs/plan.md` at `2ce93bf`).
  - It "was no better and once dropped the last sentence" (`docs/experiments.md`, commit `8255896`).

## Consequences

- The first chunk closes about 20 s into a take (ADR-015: Cohere's first chunk closed ~21.7 s after
  capture). Most of the Stop wait is the last chunk.
- The 20 s minimum matches the VAD's maximum segment length in 0.2.0. Nothing shows that 20 s beats
  shorter chunks, so measure before shortening it.
- Whisper variants also need a hard cut (`max_chunk_s` ≤ 28, enforced in `Variant`), because that
  runtime drops audio beyond 30 s.
