# Eval

The laptop tooling that measures the app's speed and accuracy against the owner's own speech, outside the Android app.

## Language

**Owner corpus**:
All **Collected takes** pulled to the laptop, each with its **Take record**, if it has one, and, once settled, its **Reference transcript**.
_Avoid_: dataset, test set, personal data

**Reference transcript**:
The text the owner meant to say in a **Collected take**, settled either by the owner in review, or without them when the **Reference models** agree and nothing in the take needs a person to check it.
_Avoid_: ground truth, gold, label

**Reference model**:
A speech model outside the app whose vote can propose a **Reference transcript**; three of them vote on a take.
_Avoid_: judge, oracle

**Found language**:
The language the laptop heard in a **Collected take** whose **Take record** names none; the take runs in it and always goes to review.
_Avoid_: guessed language

**Voter slot**:
One of the three votes on a **Collected take**, held by its first **Reference model** or one of that model's fallbacks.
_Avoid_: seat, position

**Lineage**:
The model family a **Reference model** is built on; two of one **Lineage** never vote together.
_Avoid_: family, base

**Batch**:
The **Collected takes** one added folder brought into the **Owner corpus**; the stats and the review time are counted per **Batch**.
_Avoid_: run, import

**Spot-check**:
One in ten auto-accepted **Reference transcripts** of a **Batch**, shown to the owner to learn whether the **Reference models**' agreement can be trusted.
_Avoid_: audit, sample test

**Segment**:
A stretch of a **Collected take**'s audio, cut once on the laptop and shared by every **Reference model**.
_Avoid_: chunk, window

**Disputed slot**:
A place in a **Collected take** where the **Reference models** do not all write the same words, or where none of them heard any. Case, punctuation around words, ß or ss, fillers and writing a number in words or in digits make no difference.
_Avoid_: conflict, diff

**Review queue**:
The **Collected takes** a vote did not settle, because the **Reference models** did not all write the same or a person has to check what they wrote: each states its reasons and has no **Reference transcript** until the owner or a later vote gives it one.
_Avoid_: inbox, backlog

**Feed size**:
How many audio samples the laptop replay hands to the chunker at once; three sizes give the noise floor.

**Meaning-changing error**:
An edit that changes what was said, whether or not it is a word error: a negation added, lost or replaced; a number added, lost or with another value, however it is written; or a wrong name (a **Listed term**, or in English a word the reference text capitalises mid-sentence). A spelled "one" or "ein" (also "eine", "einen", "einem", "einer", "eines") standing alone, and "einmal", does not count when it is only lost, added or swapped with the digit 1, nor "einmal" shortened to "mal" (a bare "mal" is no number); replaced by another number it counts. Taken in by a number form it always counts: a longer spelled number ("twenty one", "hundert eins", "ein hundert", "eine Million", "einundzwanzig"), a time ("nine oh one", "ein Uhr"), a price or an amount with its unit ("ein Euro", "one percent"); digits or an ordinal beside it do not make it one ("2020 ein Haus", "eine erste Version"). "once" and "eins" are never optional: lost or added they count. An edit that is wrong in two of these ways counts once.
_Avoid_: critical error, semantic error

**Accuracy guard**:
The verdict whether a run is admissible against a control on the same audio. A language passes only if, at every **Feed size**, it has no more **Meaning-changing errors** than the control and its word errors are at most a stated relative margin worse; the public clips count at each **Feed size** until the guard runs on the **Owner corpus**, which then replaces them.
_Avoid_: gate, threshold
