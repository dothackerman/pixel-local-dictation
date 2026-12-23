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
