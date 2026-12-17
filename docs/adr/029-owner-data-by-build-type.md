# ADR-029 — Owner data isolated by build type

2026-11-24 · Accepted by the owner. Amends ADR-010 and ADR-024.

## Context

Phone tests and the daily keyboard originally shared a package and data folder. Per-test folder choices and cleanup could not guarantee protection of the owner's History, dictionary, settings, recordings, receipts and clipboard. A lab app with a separate package gives tests a kernel-enforced data boundary.

## Decision

Release is `ch.og.dictation`, the owner's daily app. The debuggable benchmark build is `ch.og.dictation.lab`, installed alongside it with its own storage and model copy. The code namespace remains `ch.og.dictation`. Android holds keyboard enablement and launcher identity by component name: release keeps `.DictationImeService`, `.DictationApplication`, and exported `.SettingsActivity`. `RECORD_AUDIO` is its only permission. The input method declares one voice subtype: multiple enabled subtypes can change FUTO and Android selection.

Release does not save audio or expose the Benchmark switch. Its control for deleting recordings from earlier builds remains. The lab build can save test recordings with a visible indication. Release reads its model from the lab folder but writes no traces or receipts there; lab tracing is implemented in the benchmark source set and release uses a no-op implementation. Storage is the accessor for app data and clipboard. The lab clipboard remains in process rather than writing the system clipboard, shared across apps. Device tests use lab test and scratch folders.

The wrapper accesses only lab app data. Its build markers distinguish owner and test builds, binding each APK to its commit and build inputs. The wrapper checks both app and test markers before installation or execution. It is installed only from the main checkout but reached through its shim from any checkout (ADR-024).

For keyboard-handoff tests, the owner selects the lab voice input while retaining FUTO as keyboard, then restores the release voice input. Tests act only on lab views and prompts and FUTO's voice key, refusing ambiguous matches. If that key opens release, the test backs out and fails. Phone readiness tests read state without changing it.

Diagnostics, logs and errors contain no take text, dictionary terms, audio or editor identity: only events, booleans, counts, timings and opaque identities. Analysis tools avoid printing source exceptions that could include private data. History text stays out of saved view state, intents and task previews. Test output does not identify other apps. Synthetic audio and room audio used by rotation probes stay in memory; probe fields disable personalized learning.

A differing frame or image stops the work: the owner decides from the BEFORE/AFTER pairs; text alone is not accepted. Host frame sequences and the panel gallery provide the comparisons. The quality gate has no removed-test inventory.

## Consequences

The daily binary differs from the tested lab binary, so release smoke checks cover that gap only partly. Separate app data prevents lab tests from accessing owner data, but the clipboard requires its own isolation. The lab model consumes additional storage. FUTO routing requires owner action around handoff tests.

## Considered options

- Shared application ID with isolated per-build folders: rejected because a shared UID can still reach owner files and requires a complex fingerprint and recovery workflow.
- Read-only owner recordings in the lab build: rejected; lab data is test data.
- A listener or runner swapping roots: rejected because it can miss application startup or later processes.
- A second Android user: rejected because it makes the phone unusable during runs and needs setup.
- Clearing app data between runs: rejected because it destroys owner data.
- A debuggable daily build: rejected because tests could access owner data through `run-as`.
