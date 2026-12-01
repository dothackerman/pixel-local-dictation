# Spoken numbers: WrittenForm vs NeMo lists vs NeMo WFST

Laptop-only execution, 2026-11-24. Follows
[number-itn.md](number-itn.md). Nothing here ships; the experiment code (variant B and the NeMo run and scoring scripts) was not kept.

## Setup

| | Approach |
|---|---|
| A | `WrittenForm` as on `main` on 2026-11-24, before #72 (context-gated Kotlin rules) |
| B | A with NeMo-text-processing 1.2.0 (Apache-2.0) unit and currency lists added: 197 unit words, 179 English and 16 German currency words |
| C | NeMo ITN grammars (pynini 2.1.6.post1 WFSTs, `lower_cased`), per clause on lowercased text without punctuation; the casing of unchanged words and the punctuation are restored afterwards |

Input: every distinct saved laptop replay text of the 10 benchmark recordings in
`corpus/` (66 texts: 30 de, 36 en, several setups). Language for C: the same
stop-word guess as A. Scoring:
- **created digit:** a digit token the output has and the hypothesis lacked;
- **ref:** the same digits appear in the reference reading; **spelled:** the reference says the same value in words;
- **suspect:** neither, so either a wrong conversion or a wrong hypothesis word;
- **harm:** word errors added vs the raw hypothesis, under `tools/evaluation/score.py` normalisation (number forms count as equal there).
The per-text inputs and outputs contain transcripts, so they stay out of Git and were not kept; the
tables in this note are the record.

## Result

| 66 texts | A | B | C |
|---|---:|---:|---:|
| texts changed | 52 | 52 | 66 |
| digits created | 240 | 247 | 254 |
| … same digits in reference | 156 | 156 | 122 |
| … reference spells same value | 80 | 87 | 105 |
| … suspect | 4 | 4 | 27 |
| harm (added word errors) | 0 | 0 | 224 |
| number words left (raw: 499) | 171 | 164 | 162 |
| German `h:mm Uhr` (not Swiss) | 0 | 0 | 18 |
| run time, all 66 | 94 ms | 43 ms | 4.6 s (+ 12 s grammar build) |

- **A's 4 suspects** all follow recognizer errors: a comma the recognizer put
  inside a spoken year, and a misheard quantity. The rules converted faithfully
  what was written.
- **B vs A:** the only difference on real text is durations (number + minutes
  becomes digits), since NeMo lists minute/second/hour as units. A then left durations
  as words on purpose.
- **C:** `halb drei` → `02:30 Uhr` and `half past two` → `02:30` (wrong reading
  and leading zero). Units get abbreviated (Gramm → `g`, Minuten → `min`,
  Nummer → `Nr.`, Kilometer pro Stunde → `km/h`): that's the 224 harm. German
  times come out with a colon. A thousand split from its remainder
  (a four-digit number came out as `2000` + words).

Probes (invented sentences):

| Input | A | B | C |
|---|---|---|---|
| We had two real problems today. | unchanged | `r$2 problems` | `r2 problems` |
| Three marks on the wall. | unchanged | `km3 on the wall` | unchanged |
| He paid three rand for it. | unchanged | `r3` | unchanged |
| Wir haben vier Pfund Kartoffeln. | unchanged | `4 Pfund` | `£4 Kartoffeln` |
| I needed four minutes and two hours. | unchanged | `4 minutes … 2 hours` | `4 min … 2 h` |
| I lost ten pounds this year. | `£10` | `£10` | unchanged |
| On April three, two thousand, twenty eight we met. | `2000, 28` | `2000, 28` | `2000, 28` |

## Reading

- **Keep A.** It has the fewest suspect digits (tied with B), no harm, Swiss
  format, and runs in about 1 ms per take.
- **NeMo's lists add risk, not coverage, for this owner:** exotic currency names
  collide with English words ("real", "mark", "rand"). Durations are a style
  choice (Schreibweisungen: short numbers as words); #72 adds them to A on
  purpose.
- **NeMo's WFST grammars** are built for spoken-form ASR output and for TTS-style
  written forms (abbreviated units, `hh:mm`). On Parakeet's mixed output they
  rewrite more than numbers, and they ignore Swiss conventions. They're not
  worth putting into sherpa `ruleFsts`.
- **Open for A at the time; #72 fixes both:**
  - "pounds" as weight becomes `£`;
  - a year split by a recognizer comma becomes `2000, 28`.
- "vier Pfund" stays a weight in A only because A doesn't treat Pfund as money.
