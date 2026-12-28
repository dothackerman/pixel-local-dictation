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

**Feed size**:
How many audio samples the laptop replay hands to the chunker at once; three sizes give the noise floor.

**Meaning-changing error**:
An edit that changes what was said, whether or not it is a word error: a negation added, lost or replaced; a number added, lost or with another value, however it is written; or a wrong name (a **Listed term**, or in English a word the reference text capitalises mid-sentence; a reference written wholly in capitals shows no names). A spelled "one" or "ein" (also "eine", "einen", "einem", "einer", "eines") standing alone, and "einmal", does not count when it is only lost, added or swapped with the digit 1, nor "einmal" shortened to "mal" (a bare "mal" is no number); replaced by another number it counts. Taken in by a number form it always counts: a longer spelled number ("twenty one", "hundert eins", "ein hundert", "eine Million", "einundzwanzig"), a time ("nine oh one", "ein Uhr"), a price or an amount with its unit ("ein Euro", "one percent"); digits or an ordinal beside it do not make it one ("2020 ein Haus", "eine erste Version"). "once" and "eins" are never optional: lost or added they count. An edit that is wrong in two of these ways counts once.
_Avoid_: critical error, semantic error

**Accuracy guard**:
The verdict whether a run is admissible against a control on the same audio. A language passes only if, at every **Feed size**, it has no more **Meaning-changing errors** than the control and its word errors are at most a stated relative margin worse; the public clips count at each **Feed size**.
_Avoid_: gate, threshold
