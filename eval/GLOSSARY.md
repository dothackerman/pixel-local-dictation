# Eval

The laptop tooling that measures the app's speed and accuracy against the owner's own speech, outside the Android app.

## Language

**Owner corpus**:
All **Collected takes** pulled to the laptop, each with its **Take record** and, once settled, its **Reference transcript**.
_Avoid_: dataset, test set, personal data

**Reference transcript**:
The text the owner meant to say in a **Collected take**, settled either because the **Reference models** agree or by the owner in review.
_Avoid_: ground truth, gold, label

**Reference model**:
One of the three speech models outside the app whose votes propose a **Reference transcript**.
_Avoid_: judge, oracle

**Segment**:
A stretch of a **Collected take**'s audio, cut once on the laptop and shared by every **Reference model**.
_Avoid_: chunk, window

**Feed size**:
How many audio samples the laptop replay hands to the chunker at once; three sizes give the noise floor.
