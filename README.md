# Pixel Local Dictation

On-device English and German dictation for the GrapheneOS Pixel 10 Pro XL. Open it through FUTO Keyboard’s microphone key, speak, then tap Stop to insert the text. Speech recognition runs locally, without an Internet permission, cloud fallback or telemetry: nothing is sent anywhere.

This is an experimental Android app developed for one device and workflow, not a general-purpose keyboard replacement. Other devices and keyboard combinations have not been verified.

## Build

Build from source with an Android SDK, curl, `uv`, and sufficient disk space for the model export. Model assets and signing material are not included in Git. Export and quantize into an empty destination first: the quantization script deletes existing files in its destination.

```bash
app/assets/export-fp32.sh
mkdir models/parakeet-v3-matmul8 && models/export/venv/bin/python eval/stop_wait_sweep/quant_variant.py models/parakeet-v3-fp32 models/parakeet-v3-matmul8 MatMul
ln -f models/parakeet-v3-fp32/{decoder.onnx,joiner.onnx,tokens.txt} models/parakeet-v3-matmul8/
app/assets/fetch-assets.sh
tools/signing/set-signing-password.sh
ANDROID_HOME=~/Android/Sdk ./gradlew :app:assembleRelease
```

[assets.lock](app/assets.lock) pins downloaded assets and the built encoder checksum. The signing script requires the release keystore at `~/.keys/pixel-dictation/release.jks`, alias `dictation`, and writes its password to gitignored `local.properties`. To change that password, after it was exposed for instance, run `tools/signing/rotate_signing_password.py` in a terminal: the certificate stays the same, and the old keystore stays beside the new one, still opening with the old password, until you delete it. The selected FP32 baseline requires additional local model and dictionary provisioning; building the APK alone does not reproduce the installed baseline.

## Use

Enable the app’s input method, grant microphone permission, and enable FUTO Keyboard’s **Disable built-in voice input** setting. Then use FUTO’s microphone key:

- **Stop** finishes transcription and inserts once if the original field is still available.
- **Cancel** opens a choice inside the panel. While recording, the take pauses (the microphone stops) and you choose **Continue recording** (resumes the same take), **Stop and insert**, or **Discard take**. After Stop, choose **Keep finishing** or **Discard take** while insertion is pending. Back means Continue / Keep finishing.
- If the keyboard disappears, the phone locks, or the microphone stops unexpectedly, capture ends. Open **Settings → History** to copy recoverable text. If insertion is uncertain, check the original field before pasting.
- Open the app’s **Settings → Dictionary** to edit vocabulary. Changes apply to later takes, not a recording already in progress.
- **Settings → Collect takes for development** is off until you turn it on. While it is on, finished takes are kept on the phone with their audio and text ([Privacy](#privacy)). **Settings → Delete Collected takes** removes them, and turning the switch off offers the same.

English or German is selected automatically, with one language per take. German output uses Swiss spelling (`ss` instead of `ß`). Mixed-language conversation and speaker diarization are outside scope.

To return to FUTO’s built-in recognition, disable its **Disable built-in voice input** setting before removing this app.

## Status and limits

The provisional baseline uses Parakeet v3 FP32 on CPU, beam 8 and dictionary score 1.5. It was selected for its accuracy/wait-time trade-off, not because it passed every original acceptance threshold. Missing provisioning can select the historical INT8 fallback; an explicitly saved empty dictionary keeps the FP32 configuration without vocabulary assistance.

Recognition can still change meaning, including negation, numbers and units. Review dictated text before sending it. Dictionary edits are supported, but arbitrary new entries have not been accuracy-validated. Startup delays, longer battery-only model retention and some keyboard handoff behavior remain unresolved or unverified. Recorded timings are specific observations, not performance guarantees.

Current work is tracked in [GitHub Issues](https://github.com/dothackerman/pixel-local-dictation/issues).

## Privacy

History keeps ordinary-field transcripts on this device until you delete them. You can delete one take or clear History. Password, no-personalized-learning and unrecognized fields show a recovery-unavailable notice. A sudden process death can lose all speech since the last saved text, including the entire take before its first checkpoint.

Audio stays in memory and is discarded after the take, unless the take is kept as a **Collected take** (audio plus transcript). The release build writes audio to storage only for takes that start while **Settings → Collect takes for development** is on; the lab build used for phone tests collects without a switch. The panel marks such a take "corpus collection: saving audio"; between takes the mark shows the current setting. Model downloads are separate from on-device inference.

Nothing the app stores goes into a cloud backup or a device-to-device transfer, by two means. Android never backs up or transfers `no_backup/`: History, Take records and, in the release build, Collected takes, the collection switch and the fill levels lie there. All other app storage, such as the dictionary, the settings, the lab build’s Collected takes (under `files/`, for the pull) and the export folder, is excluded by the [data extraction rules](app/src/main/res/xml/data_extraction_rules.xml), which name every storage domain for both; `allowBackup="false"` also turns cloud backup off. The rules declare nothing for Android 16’s transfer to other platforms.

Each take, cancelled and discarded ones included, leaves one **Take record**: a JSON line (schema `dictation.usage/1`) in a monthly file in app-private storage, excluded from backup and device transfer. It holds no words and no audio:

- the hour the take started, with its timezone, never minutes or seconds;
- audio length, and the number and lengths of the pauses the voice detector found (seconds);
- language, `de` or `en`, only when the transcript holds at least two different common words of one and none of the other, else null; a discarded take has none;
- the target app’s package name, or `private` for password and no-personalized-learning fields;
- Stop wait, and the audio still undecoded at Stop, audio captured after Stop included (seconds);
- outcome: `stop` (Stop was pressed), `discard` (Discard take) or `cancel` (ended with neither, for example because the phone locked);
- whether the text was inserted, and the configuration the take ran on (the recognizer label described below).

A take leaves no record when the app’s process dies before it ends, when its start fails before recording is set up, or when the record cannot be written (the log then says so).

A Take record leaves the phone only by the owner’s pull, and this version offers none ([Export](#export) only moves it within the phone). The [field register](app/src/main/kotlin/ch/og/dictation/takerecord/TakeRecordField.kt) names the question each field answers and how long it is kept (three months). When a take’s record is written, monthly files older than that are removed: that take’s month and the three before it stay, so a record stays three to four months, and longer while no take is made. Only the month in a file’s name counts, also for the Take record files that wait for the next Export (`exporting/take-records-YYYY-MM-<random id>.jsonl`); files named otherwise are left alone. A removal that fails leaves the take alone (the log says so). A phone clock set far forward makes the next take remove the files of the real months.

A **Collected take** lies in app-private storage, under `no_backup/` in the release build: a WAV and a JSON sidecar with `text` (the transcript as History got it at Stop), `configuration` and `takeRecord` (the take’s record, as the app serialised it for the record file; it is there even when writing that file failed). Finished means stopped and inserted. Cancelled, discarded and interrupted takes and takes in fields History does not save are not collected. A take whose insertion was rejected is not collected either. Nothing is collected while the provisioned baseline writes live receipts, because such a live check stores timing and identity receipts only, never recordings. A Collected take’s file name and file time carry the time to the millisecond, although its record keeps only the hour. Clearing History leaves Collected takes; **Settings → Delete Collected takes** removes them, exported ones included, along with any take still running at that moment, and turning collection off asks whether to delete them. Neither touches a Take record. A take keeps what was decided when it started, whatever the switch says later. They leave the phone only by the owner’s pull, and this version offers none ([Export](#export) only moves them within the phone).

Collection stops at 300 takes in each of three groups, by the language in the Take record: German, English and unclear. Nothing is replaced: a take of a full group is not kept, although the panel marks it while another group has room. Once all three are full, no take is collected or marked. Settings shows each group’s fill level. It is a stored count, not a count of files, and only **Delete Collected takes** resets it; an exported take still counts. A take is counted before its files are written, so a crash in between leaves the count too high, never too low. Recordings that earlier builds saved are not counted; the release build moves them under `no_backup/` when its process starts, never overwriting one, leaves in `files/` (excluded by the rules) what it cannot move, and **Delete Collected takes** removes them from both folders.

### Export

**Settings → Export** moves every Take record file and every Collected take out of app-private storage into the export folder, `export/` in the app’s own external files folder. That is not app-private storage: it is where a later pull is meant to read without debug access. Nothing is written there without that tap. The app needs no storage permission for it. The files stay there until the laptop pulls them (no pull exists yet). **Delete Collected takes**, and the same offer on turning collection off, removes the exported Collected takes too; it never touches a Take record, exported or not, so exported Take records wait there for the pull. The three-month removal does not reach exported Take record files; it does reach the Take record files that wait in private storage for the next tap because Export has not moved them.

A record file arrives as `take-records/take-records-YYYY-MM-<random id>.jsonl`, whole lines only, so two exports of one month never share a name. A Collected take arrives as `collected-takes/<name>/` with `<name>.wav` and `<name>.json`. Names ending in `.part` are unfinished copies. Export copies each item and flushes it to storage before it removes the original and overwrites nothing: after an interrupted or failed Export, a second tap finishes it. An item that is exported again this way keeps its name and bytes, so a pull can tell it from a new one. In the lab build, a tap moves Collected takes out of `files/benchmark`, which `phone pull` reads; they cannot be pulled from the export folder, which no pull reads yet. Settings says how many moved, that there was nothing to export, or that it failed; after a failure some items may already have moved.

`configuration` names what the take’s own runtime opened, as live receipts do: `<model> family=<family> decoding=<method> beam=<paths|none> dictionary=<score|none> sherpa-onnx-<version> fingerprint=<8 hex>`, or null if none. The fingerprint is the start of a SHA-256 over every `Variant` setting in a fixed order, so configurations differing in anything else (threads, blank penalty, cutting, post-processing) stay apart; the dictionary’s score counts, its content does not. Receipts of earlier builds carry the label as `recognizer`; there the exact string `parakeet-v3-matmul8 sherpa-onnx-1.13.8` means recognizer unknown, never `parakeet-v3-matmul8`.

The logs, traces and error reports the app writes contain no take text, dictionary terms, audio or editor identity. App code logs only through one diagnostics module, which takes a fixed event name with booleans, numbers and opaque ids, and writes an exception as its class and stack frames, never its message.

A crash is different: Android writes its own entry, exception message included, and the app cannot stop it, so it installs no crash handler. Instead, every exception message written in app code is fixed text, which the host checks enforce for the forms listed by `python3 tools/message_guard.py --help`. A library's own exception may still quote the input it failed on.

Personal recordings, transcripts, dictionaries, signing credentials and evaluation evidence stay outside Git. Private lab files belong in gitignored `corpus/`; do not include them in issues or pull requests.

## Contribute

[ADRs](docs/adr/) record the decisions and their evidence.

In a fresh clone, install the pre-commit hook from the checkout root:

```sh
git config core.hooksPath checks/git-hooks
```

Run host checks with:

```sh
python3 checks/quality.py
```

This runs Python regression tests, Kotlin unit tests, instrumentation compilation and Android lint offline, not device tests. The pre-commit hook runs the staged version of this gate, which skips Gradle when the build inputs equal those of the last passing Gradle run. Host checks alone do not establish recognition quality or keyboard usability.

### Install the gate

The gate is the protected phone wrapper plus the instructions, settings and hooks that coding agents run under. You, the owner, install it from the main checkout (not a worktree):

```sh
bash tools/gate/apply.sh
```

Do this after cloning, and after every merge or branch you trust that changed `tools/phone` or `tools/gate/`. Review those changes first. The script stages the installed files; commit them.

## License

Copyright 2026 dothackerman. [MIT License](LICENSE). Third-party components and model assets retain their respective licenses.

Bundled with the app (`app/src/main/res`), each under its own licence in [licenses/](app/licenses/):

- [Big Shoulders Display](https://github.com/xotypeco/big_shoulders) (weights 700, 800) and [Public Sans](https://github.com/uswds/public-sans) (weights 400, 600): SIL Open Font License 1.1 ([OFL-BigShouldersDisplay.txt](app/licenses/OFL-BigShouldersDisplay.txt), [OFL-PublicSans.txt](app/licenses/OFL-PublicSans.txt)). Static instances of the [google/fonts](https://github.com/google/fonts) variable fonts, subset to Latin; the font names are unchanged (no Reserved Font Name applies).
- [Material Symbols](https://github.com/google/material-design-icons) (Sharp, as `drawable/ic_*.xml`): Apache License 2.0 ([Apache-2.0-MaterialSymbols.txt](app/licenses/Apache-2.0-MaterialSymbols.txt)). `ic_marker_cut_short` and `ic_marker_uncertain` are drawn for this app.
