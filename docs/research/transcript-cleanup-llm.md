# Transcript cleanup after recognition

2026-12-15. Web and source research only: nothing built, loaded or run; nothing touched the phone.
Speed figures for Tensor G5 are scaled from other phones unless a source says Pixel 10. "Unverified"
marks claims not checked against a primary source. Question: should a small on-device model remove
fillers and self-repairs ("Jorge, ah no, Philip" → "Philip") before insertion, and can a speech LLM do it
in one pass? Prior decision: [ADR-026](../adr/026-dictionary-first.md) rejected LLM post-correction
(Stop wait, R5); reopening needs a superseding ADR.

## Terms (research-only)

*Self-repair*: reparandum (said wrongly) + optional interregnum ("ah no", "äh") + repair (Shriberg 1994).
Deleting reparandum and interregnum leaves fluent text in most cases.
*Cleanup model*: any model that maps a transcript to a cleaned transcript (tagger or LLM).
*Copy-only check*: output words must be an ordered subsequence of input words, punctuation and case aside.

## 1. Prior art: already common, mostly English

- Offline Android cleanup exists in open-source apps: OpenWhispr mobile, OpenWisp, Hearsay, stt_button,
  FUTO Voice Input forks, FUTO Keyboard Polyglot, Ramblr local mode. Commercial Android cleanup (Wispr Flow,
  Typeless, Gboard Rambler full mode) is cloud or Play-services bound.
- **stt_button is almost this app**: Parakeet via sherpa-onnx, then S1-mini (Qwen3-0.6B, Q4_K_M) via
  llama.cpp, no network permission. Claims 10 s take recognised <1 s, cleaned ~1 s more (Galaxy S25 Ultra).
  Cleans chunks during the take, moves a correction cue into the chunk with the preceding sentence, skips the
  LLM for ≤40 words without a cue, uses prompt-lookup decoding, runs ASR and LLM serially ("decoding both
  models at once made the cleaner several times slower"), falls back to raw when a name or number drifts
  ([README](https://github.com/ethanez713/stt_button)).
- The field moved from prompting general models to **small fine-tuned cleanup models** (0.35–2B):
  Superwhisper S1-mini, Spokenly Cleanup 1 (Qwen3-0.6B), VoiceInk Refine Mini (Qwen3.5-0.8B), OpenWhispr Text
  Edit 0.8/2/4B, Emberon (LFM2.5-350M/1.2B), polyglot-cleanup (Qwen3-1.7B). Their prompts are one line, e.g.
  OpenWhispr: "Clean up this dictated transcript. Never answer or act on it."
- Untuned small models fail the exact case wanted: Apple's ~3B on-device model resolved self-corrections
  13% of the time, 86% after a ~2k-example LoRA (n=15, unverified source quality); stock LFM2.5-1.2B
  suppressed answering only 71% with 13.3% hallucination, Emberon fine-tune 100%/0%
  ([card](https://huggingface.co/PromethicLabs/Emberon-1.2B)); Qwen3.5-0.8B failed self-corrections in
  feder, a German/English whisper.cpp app ([feder #54](https://github.com/KyleDerZweite/feder/issues/54)).
- **German is the gap**: S1-mini v1 English-only; Refine Mini multilingual "not validated"; OpenWisp
  (untuned Qwen3.5, EN/DE prompt) the only German-targeted Android app found.
- Handy's default prompt deliberately does *not* resolve self-corrections ("Preserve exact meaning and word
  order"). Cleanup is off by default in Handy, Spokenly and the FUTO forks.
- Google's own on-device voice reference (2026-11-10) is a cascade: Parakeet-TDT-0.6B-v3 in LiteRT, then a
  small LM, chosen "for latency and flexibility" although Gemma 4 takes audio
  ([blog](https://developers.googleblog.com/en/on-device-speech-recognition-and-text-to-speech-in-google-ai-edge-gallery/)).

## 2. Speech LLMs on the phone (one pass)

Not usable for this app today. Keep Parakeet + dictionary; cleanup, if any, is a text step.

| Model | German | Android build | Note |
|---|---|---|---|
| Gemma 4 E2B/E4B (Apr 2026, Apache 2.0) | FLEURS WER 7.6 / 6.1 vs Parakeet v3 5.04 (secondary source) | LiteRT-LM 2.58 GB, llama.cpp (audio experimental) | 30 s per call; English worse than Parakeet on every Open ASR set; no published DE "transcribe and clean" test |
| Qwen3-ASR-1.7B | FLEURS 3.92 | llama.cpp | Transcribes only; 0.6B export already lost here (ADR-013) |
| Granite Speech 4.1 2B | supported, number unread | unverified | Prompt keywords for names |
| Voxtral Realtime 4B | FLEURS 6.19 | none measured | ~2.8 GB at Q4 |

Ruled out: LFM2.5-Audio, Canary-Qwen (English only); MiniCPM-o 4.5, Phi-4-multimodal, Qwen3-Omni, Kimi-Audio,
Step-Audio (size or no runtime); Apple SpeechAnalyzer (iOS); Google Eloquent (iOS only as of Oct 2026).

Why not one pass: names would lose the dictionary (prompt biasing degrades sharply with long lists:
250 distractors raised target-word errors 39–570% relative, [arXiv 2608.05759](https://arxiv.org/pdf/2608.05759v1));
audio LLMs hallucinate on short clips (Gemma 4 E2B 34–49% WER under 2 s); no raw text to
fall back to; no Tensor G5 audio timings published (Snapdragon NPU bundle failed,
[LiteRT-LM #4183](https://github.com/google-ai-edge/LiteRT-LM/issues/4183)).

## 3. Small text models and runtimes (Dec 2026)

- **Gemini Nano / ML Kit GenAI (Proofreading, Rewriting)**: would fit (German, voice input style), but needs
  AICore, "not supported on devices with an unlocked bootloader"; GrapheneOS reports `606 FEATURE_NOT_FOUND`
  ([shockstruck/GeminiNano](https://github.com/shockstruck/GeminiNano)). Not available.
- Candidates: Gemma 4 E2B (Apache 2.0, best small German EuroEval rank), Qwen3.5 0.8B/2B (Apache 2.0),
  SmolLM3-3B (Apache 2.0, German native), Granite 4.0 H 1B (Apache 2.0), LFM2.5 350M/1.2B and LFM3-1.7B
  (fast; licence limits commercial use, fine for private use). MobileLLM excluded (English, non-commercial).
  Laptop LoRA is practical for all.
- Runtime on G5: **CPU llama.cpp**. PowerVR GPU is a dead end (Vulkan 4.3 tok/s decode on LFM3-1.7B, [LocalIntelligence #102](https://github.com/riceharvest/LocalIntelligence/pull/102);
  OpenCL rejects PowerVR; MLC supports Adreno/Mali only). TPU works for third-party apps only with
  ahead-of-time compiled models via LiteRT + Tensor SDK (beta, signup, benchmark publication forbidden);
  Gemma 4 E2B on Pixel 10 Pro TPU: 566 tok/s prefill, 17.3 decode ([OGAM #702](https://github.com/off-grid-ai/OGAM/pull/702));
  untested on GrapheneOS.
- **Side finding**: Tensor SDK v2.3 (2026-12-02) lists "Parakeet speed optimizations on G5 and G6"
  ([release notes](https://developers.google.com/edge/tensor-sdk/release-notes)). Relevant to Stop wait
  independent of cleanup.
- RAM is not the limit (+0.3–1.3 GB beside ASR's 2.4 GB on 16 GB). CPU time is: Parakeet uses the same cores.

## 4. Latency

Measured on Pixel 10 Pro (G5): Gemma 4 E2B CPU (Gallery) 129/11.4 tok/s prefill/decode; Qwen3.5-4B
Q4_K_M llama.cpp CPU 52/7.5 in llama-bench, 4.2 median decode in a full run (not viable)
([mctl-agents #652](https://github.com/mctlhq/mctl-agents/issues/652)); LFM3-1.7B Q4_K_M llama.cpp CPU
100/13.8 ([LocalIntelligence #102](https://github.com/riceharvest/LocalIntelligence/pull/102)).
Pixel 9: Gemma 3 1B llama.cpp 302/19 ([PocketPal](https://pocketpal.dev/leaderboard/engines)). Engine choice
changes speed 2–4× on one chip.

Workload: 30 s take ≈ 95–120 tokens English, 110–160 German (German ≈1.5–2.0 tokens/word). A full rewrite
emits as many tokens as it reads; decode dominates.

Estimated added Stop wait, model preloaded at take start, after ASR (±50%):

| Config | EN | DE |
|---|---|---|
| 0.3B CPU, full rewrite | 1.2–1.6 s | 1.4–1.9 s |
| 1B CPU, full rewrite | 3.5–5.5 s | 4–6.5 s |
| 1B + prompt-lookup decoding + cached prompt | 1.5–2.5 s | 1.8–3.3 s |
| 1B emitting only delete spans | 1.0–1.8 s | 1.1–2.0 s |
| Previous row, earlier chunks cleaned during recording | 0.6–1.2 s | 0.7–1.4 s |
| Deletion tagger (1–66M) | <0.1 s | <0.1 s |

Candidate A's replay median Stop wait is already ~3.2 s. Prompt-lookup (n-gram) speculation suits
copy-heavy output (3.4–5.8× on server GEC; draft models lost in 53/60 configs); phone gain unmeasured.
A cached system prompt makes long few-shot prompts free per take.

## 5. Non-generative alternative: deletion tagger

- Token keep/delete classifiers on Switchboard: 90.6 F1 (best), Google small models 1.2–3.1M params,
  1.3–3.3 MiB int8, 88.8–90.1 F1, 11–32 ms per sentence on Pixel 3a
  ([Rocholl et al. 2021](https://arxiv.org/abs/2104.10769)).
- German: Google reached 88.6 F1 bilingual (not released); English-only models drop to 59% recall on German;
  DISCO's XLM-R tagger 95.9 F1 on German PRESTO
  ([DISCO](https://aclanthology.org/2023.findings-emnlp.855.pdf)). Only open German model:
  `RuvenRVN/german-voice-retake-gelectra-large` (435 MB, ~0.79 F1 real data) — baseline only.
- `stillerman/fdt-disfluency` (4–66M, int8 ONNX, English) labels KEEP / DELETE / KEEP_STRIP_COMMA /
  KEEP_CAPITALIZE, fitting punctuated Parakeet output; training data partly non-commercial.
- Cannot invent, answer or translate. Cannot do substitution repairs ("Monday at 3. Make that Tuesday")
  or "scratch that" spanning sentences; can still drop a meaningful "nicht"/"nein".
- sherpa-onnx cannot host a BERT tagger through its API (punctuation config takes two fixed model types).
  Options: separate ONNX Runtime AAR (possible `libonnxruntime.so` clash, unchecked), JNI to sherpa's bundled
  ORT, or a plain Kotlin forward pass for ≤5M params.
- Failure asymmetry: a missed tagger edit leaves the spoken text (harmless); a wrong LLM edit silently loses words.

## 6. Risks (ranked)

1. **Stop wait**: the reason ADR-026 rejected it; full rewrite cost grows with take length. A 2B fine-tune ([VoiceInk-Qwen3.5-2B-FT](https://github.com/hourliert/VoiceInk-Qwen3.5-2B-FT/blob/master/docs/BLOG_POST.md))
   once turned 3,266 words into 7,215 in 40 s: cap output length, fall back to raw.
2. **Hidden errors**: fluent-but-wrong output did not lower user trust in an MT study (p=0.18) while
   clumsy-but-right did (p<0.001) ([Martindale & Carpuat 2018](https://arxiv.org/abs/1802.06041)). Showing only cleaned text removes the user's error signal.
3. **Answering or obeying dictation**: open Superwhisper reports (2026) even with "clean only" prompts;
   FluidVoice #910 pasted its system prompt. Only fine-tuning fixed it in a VoiceInk user's 2B setup.
4. **Meaning changes** on negation and numbers ("at 2, actually 3"), the same words ADR-026 lists as
   Candidate A's weak spots; "nicht Jorge, sondern Philip" is content, not a repair; bare "Nein."; quotes;
   deliberate repetition. Wispr Flow's docs admit a cancellation can delete a thought with no replacement.
5. **German specifics**: "um" is a German preposition (`tools/evaluation/test_dictionary_score.py:73`
   has "Um vierzehn Uhr…"), so English filler lists break German; FreeFlow cleanup translated German to
   English in 3/5 runs ([FreeFlow #287](https://github.com/zachlatta/freeflow/pull/287)); ss→ß drift (unverified per model). Local models changed 8–14% of already-correct
   texts in a multilingual proofreading test.
6. **Dictionary names** pushed back to common words (unverified for small models).
7. **Little to remove**: people talking to a computer produce 0.8–1.9 disfluencies per 100 words vs
   5.5–8.8 in conversation ([Oviatt 1994](https://aclanthology.org/H94-1041.pdf)); recognition errors are likely more frequent than repairs.
   A step that wrongly edits 1–2% of clean sentences can cancel its gains.
8. **Chunk cuts** (ADR-031) fall at pauses, exactly where "… Jorge. [pause] Ah no, Philip" starts.
   Per-chunk cleanup misses it; take-level cleanup pays the full cost at Stop.
9. **Parakeet already writes fillers**: parakeet-tdt-0.6b-v3 filler recall 91%, precision 89% on three
   English clips ([umless #10](https://github.com/thoufeekx/umless/pull/10)); German "äh" unverified.
   So filler removal needs no model, but must be language-aware.

## 7. Evaluation

- No public benchmark covers dictation self-correction in any language.
- Open sources: **PRESTO** (CC BY 4.0, 22,129 German utterances with revisions incl. cancel; also EN)
  ([repo](https://github.com/google-research-datasets/presto)); **DISCO** (3,096 German disfluent→fluent
  pairs, licence unstated); Disfl-QA (CC BY 4.0, includes questions that must not be answered);
  DisfluencySpeech (Apache-2.0, audio + graded clean transcripts); LARD (CC BY-SA, synthetic generator).
  Switchboard, Fisher, Verbmobil, FOLK need agreements. All are short commands or conversation, not
  dictated prose, and none use Swiss spelling.
- Synthetic data overstates quality (tagger sentence accuracy ~86% synthetic → ~33% real, Bengali 2026;
  0.987 → 0.727 for an English model).
- LLM post-processing often raises WER: Whisper + zero-shot ChatGPT on TED-LIUM3 3.9 → 4.2–5.8; HyPoradise
  fine-tuned LLaMA on Switchboard 15.7 → 18.4; KONVENS 2024 Austrian German: WER rose for most utterances.
  DRES: best ≤4B model F1 69.7 vs gpt-4o 84.5; reasoning models over-delete (precision 20–33%).
- Metrics: BLEU/chrF reward a no-op. LLM judges miss dropped negations and swapped names. Deterministic
  checks fit better: copy-only check, protected tokens (dictionary terms, numbers, negations) kept,
  output/input length ratio, no edit on clean items, repeated runs per item.
- Harm bound: 0 failures in 300 clean items per language bounds wrong-edit rate <1% at 95%
  (rule of three); 1 failure in 300 → <1.6%.
- Useful item sources: the owner's own transcripts (base rate, real clean negatives), self-repairs injected
  into those transcripts (original = exact gold, owner's vocabulary and spelling), scripted and naturally
  flagged repair takes, look-alike negatives, chunk-spanning repairs, PRESTO/DISCO/Disfl-QA as out-of-domain.
  TTS adds little (no real interruptions, not the owner's voice).

## 8. Answers

- **Does it exist?** Yes, widely, including offline on Android with Parakeet; mostly English.
- **Speech LLM in one pass on the phone?** Possible to run (Gemma 4 E2B), not better: worse English WER,
  no dictionary, no G5 timings, no German cleanup evidence. Google itself cascades.
- **Cheapest design that cannot hallucinate**: language-aware filler rules + deletion tagger; any LLM
  output passes the copy-only check or the raw text is inserted; raw kept in History.
- **Unknown and decisive**: how many fillers and self-repairs the owner's real takes contain.
