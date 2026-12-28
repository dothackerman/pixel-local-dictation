# App

The dictation app on the owner's GrapheneOS Pixel: FUTO Keyboard's microphone key opens it, and it inserts English or German text recognized on the phone.

## Dictation

**Take**:
One recording, from panel open to Stop or cancellation.
_Avoid_: session, dictation session, recording session

**Stop wait**:
The time from pressing Stop until a **Take**'s text is inserted.
_Avoid_: latency, finalization time

**Rotation hold**:
The short time after an identified rotation in which the panel is gone but the **Take** keeps recording (or, in the **Stop wait**, keeps finishing with its result held), nothing is inserted, and the panel is expected back.
_Avoid_: grace period, decision window

**Chunk**:
A part of a **Take**, cut at a pause, decoded alone while recording continues.
_Avoid_: segment, window

**Held text**:
A **Take**'s text that could not be inserted, or whose insertion could not be confirmed, kept until the owner copies or discards it or it is cleared for safety.

## Recognition models

**Encoder**:
The model stage that turns sound features into a description of the speech; the largest share of recognition work.

**Candidate A**:
Parakeet v3 FP32 on CPU, beam 8, **Dictionary** score 1.5; the owner-selected provisional baseline since 2026-10-27.

**Historical control**:
The selective INT8 Parakeet pipeline with greedy decoding that the app shipped before **Candidate A**.
_Avoid_: old default, INT8 baseline

**Runtime session**:
One model file loaded and prepared by the runtime with fixed options, created once and reused by many **Takes**.
_Avoid_: session (bare), model session, inference session

## Dictionary

**Dictionary**:
The owner's list of names and terms that biases decoding toward them.
_Avoid_: word list, lexicon, hotwords (the sherpa-onnx option name, in code only)

**Dictionary entry**:
A name or term in the **Dictionary**, possibly containing several words.

**Listed term**:
A word that belongs to a **Dictionary entry**.

**Boost**:
The score bonus a token gets while it continues a **Dictionary entry**.
_Avoid_: bias score, hotword score

## Usage and corpus

**Take record**:
The facts about one **Take** without any of its words or audio: when it started (to the hour), length, pauses, language, target app, **Stop wait**, audio not yet decoded at Stop (audio captured after Stop included), outcome, whether insertion succeeded and the configuration.
_Avoid_: telemetry, usage log, receipt

**Corpus collection**:
Saving each finished **Take**'s audio, together with a copy of its History transcript, for the **Owner corpus**. In the **Lab build** every finished **Take** is collected; in the release build only during the owner's opt-in. In both, only until the cap of the **Take**'s language group (German, English, unclear) is reached.
_Avoid_: recording switch, benchmark switch, dev mode

**Collected take**:
A **Take**'s audio plus the app's transcript as it was at Stop, saved during **Corpus collection**.
_Avoid_: kept recording, benchmark recording, sample

**Export**:
The owner's tap in Settings that moves **Take records** and **Collected takes** out of the app's private storage, to where the laptop can pull them.
_Avoid_: sync, upload, backup

## Phone work

**Owner data**:
The owner's **Dictionary**, History (transcripts and their checkpoints), History notices, app settings, recordings and receipts collected in daily use, and clipboard; never the speech model or test output.
_Avoid_: user data, personal data, app data, real data

**Lab build**:
The debuggable build, its own app `ch.og.dictation.lab` beside release, so Android keeps its data apart from **Owner data**; its build marker says `layout=test` (Gradle calls it `benchmark`).
_Avoid_: benchmark build, test build, debug build

**Visit**:
One connected phone lab period, from installing the **Lab build** beside release until removing it; release is never touched.
_Avoid_: phone session, lab session

**Guided check**:
A scripted check on the **Lab build** with test data, one step per screen, that the owner performs and marks Passed, Failed or Not observed.
_Avoid_: owner visit, manual test, acceptance run

**Smoke check**:
A short check by the owner on the release build with their own data, after a new release is installed.
_Avoid_: sanity check, manual check, owner test

**Lab run**:
A measurement on the phone that the owner asked for (accuracy, **Stop wait**, startup, geometry or rotation traces); it reports numbers, never passes or fails, and runs in the **Lab build** on data pushed from the laptop.
_Avoid_: lab test, benchmark test, experiment run, phone test

**Kept model copy**:
The speech-model files on the laptop, laid out as in the phone's lab folder; its paths say which lab-folder files are the speech model, and a changed model is pushed back from it.
_Avoid_: model backup, model snapshot

**Switch copy**:
The copy of all app data except the speech model, with both APKs, taken once on the unmarked build before release replaces it; only the owner deletes it.
_Avoid_: switch snapshot, full backup

## Code

**Wiring**:
What one app process is built from: the recorder factory, the storage and the engine. One immutable value per process; a **Take** keeps the value it started with, and tests replace it only for their own scope.
_Avoid_: environment, container, hooks

**Editor port**:
The only way take code reaches the editor: write text, read the text before the cursor, read the extracted text's length, and compare connections (the one a **Take** started on, the one written to, the live one). It decides nothing.
_Avoid_: input connection wrapper, editor adapter, commit helper

**Take diagnostics**:
What take code tells and asks the build it runs in: the rotation trace, the startup trace and the panel's geometry, which only the **Lab build** keeps, and whether a **Take** is collected, which both builds answer. Each event gets the **Take**'s facts as arguments (take active, live session, view and take numbers, rotation); diagnostics never read take state back. Whether a **Take** can become a **Collected take** is decided once, at its start; only its end can rule it out.
_Avoid_: trace helper, rotation logger

**Delivery hold**:
A reason, kept in the take session, why a finished result is not dispatched yet: a **Rotation hold**, or the open finishing choice. The result is dispatched when no reason is left.
_Avoid_: hold flag, delivery lock, paused delivery

**Take controller**:
Holds all take state and makes every take decision, on the IME main thread, without Android. The keyboard service is its adapter and holds no take state: it forwards Android's callbacks to it in their order, counts rotations, builds the panel and carries out the effects it asks for.
_Avoid_: take manager, take state machine, service logic, take control

**Take host**:
What the **Take controller** asks of the keyboard service: six effects (show the panel frame, return to the previous keyboard, request the panel, copy, ask for the microphone permission, record a History notice) and three facts it reads when it decides (microphone permission, capture silenced, current field).
_Avoid_: callbacks, service interface, view

**Take scheduler**:
The **Take controller**'s one thread: post, cancellable delayed post, and the one FIFO executor that the take session and History deliver on. It has no clock.
_Avoid_: handler, main executor, timer

**Take microphone**:
The only way the **Take controller** reaches the process's one microphone: read who owns it now (a capture holds it, its release failed), retry a failed release, and set or accept the explicit-start rule (a panel shown again starts no **Take** by itself). The capture itself comes from the **Take opener**.
_Avoid_: microphone owner (the implementation), microphone manager, audio port

**Take opener**:
Opens one **Take** from the **Wiring** read at its start: its microphone capture, and its session from the engine with History attached. Returns the opened take (session, History side, live receipt, and where its **Take record** and its **Collected take** are kept).
_Avoid_: take factory, session builder
