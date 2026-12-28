# Product

<!-- impeccable:product-schema 1 -->

## Platform

android

## Users

The owner of a GrapheneOS Pixel 10 Pro XL, dictating in German and English through FUTO Keyboard.

## Product Purpose

Private, local dictation with fewer wrong words at an acceptable Stop wait. Dictionary management must be quick enough for everyday use.

## Operating Context

FUTO's microphone key opens a take. Stop inserts the result once; Cancel inserts nothing. Settings owns dictionary management; recording uses the saved dictionary automatically.

## Capabilities and Constraints

No network permission, no account. One bilingual dictionary supports words and multi-word terms without language selection. Existing takes retain their original dictionary; changes apply to subsequent takes. An empty dictionary means no vocabulary help with the same recognizer; the UI must not suggest otherwise. Historical experiment identities remain immutable. Every take leaves a content-free Take record on the phone (length, pauses, language, target app, Stop wait, outcome, configuration; no words, no audio), kept about three months (exported record files, and those an interrupted Export set aside, are not removed by age), so that speed and accuracy work follows real use. It leaves the phone only by the owner's pull.

Corpus collection ("Collect takes for development" in Settings) is off until the owner turns it on; the lab build always collects. While it is on, the panel marks the take (between takes, the current setting) and the app keeps each finished take's audio and transcript on the phone, at most 300 each for German, English and unclear language, never replacing one. Private-field, cancelled and discarded takes are never kept. The owner deletes them with Settings → Delete Collected takes, also offered on turning collection off; clearing History leaves them. No cloud backup or device transfer carries them: the release build keeps them, the switch and the fill levels in `no_backup/`, which Android never backs up or transfers, and backup rules exclude everything else the app stores. They leave the phone only by the owner's pull. Export in Settings is the owner's one step towards it: it moves Take records and Collected takes into the app's export folder, the only copy from then on, until the laptop pulls them. Delete Collected takes removes the exported Collected takes too and never a Take record: exported Take records wait there for the pull.

## Product Principles

- Keep recording focused on recording.
- Make adding and correcting terms quick, with immediate per-entry saving.
- Make recovery easy; failures preserve the previous usable configuration.
- Describe measured recognition gains honestly; arbitrary new entries are not accuracy-validated.
