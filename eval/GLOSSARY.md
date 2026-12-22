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
A word error that changes what was said: a negation added, lost or replaced, a number whose value differs, or a wrong name (a **Listed term**, or in English a word the reference text capitalises mid-sentence).
_Avoid_: critical error, semantic error

**Accuracy guard**:
The verdict whether a run is admissible against a control on the same audio. A language passes only if, at every **Feed size**, it has no more **Meaning-changing errors** than the control and its word errors are at most a stated relative margin worse; the public clips count at each **Feed size**.
_Avoid_: gate, threshold
