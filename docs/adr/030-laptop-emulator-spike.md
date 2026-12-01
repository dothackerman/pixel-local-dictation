# ADR-030 — Laptop emulator spike

2026-11-30 · [#93](https://github.com/dothackerman/pixel-local-dictation/issues/93) · Follow-up to ADR-029.

The laptop's agent sandbox could not boot the AOSP emulator. Zero of the 11 named checks ran on it.
The [#92 batch](https://github.com/dothackerman/pixel-local-dictation/issues/92) remains the phone
reference. Emulator adoption remains the owner's decision.

## Evidence

| Point | Result |
|---|---|
| KVM in the sandbox | Failed. The owner installed Emulator 37.3.10 and reported that host `kvm-ok` passed. In the standard agent sandbox, `/dev/kvm` was absent and `emulator -accel-check` exited 8. An isolated headless launch exited 1 with “x86_64 emulation currently requires hardware acceleration.” KVM was unavailable to this run. |
| Plain AOSP | AVD creation worked for `system-images;android-37.0;default;x86_64` rev 6. The AVD says `tag.id=default` and `PlayStore.enabled=no`. Offline partition inspection found LatinIME and no GmsCore, Phonesky or GoogleServicesFramework app entry. Boot failed at the KVM check. [Android system images](https://developer.android.com/studio/run/managing-avds#system-images) |
| Test-only x86_64 ABI | Packaging worked using a throwaway Gradle init script and a disposable signing key. The stock lab APK failed the x86_64 assertion. The variant override packaged all four sherpa-onnx AAR libraries under `lib/x86_64/` in `ch.og.dictation.lab`. The instrumentation APK `ch.og.dictation.lab.test` targets the lab app and carries no native libraries. The arm64-v8a release APK was byte-identical across both builds. The x86_64 runtime inventory hash begins `7ed5e3a858da`, while Candidate A requires `cfe152d57386`, which the stock lab APK matched. |
| Stand-in keyboard | Build worked. A separate test IME APK had an accessible Voice input button, calls to `getShortcutInputMethodsAndSubtypes` and `switchInputMethod` in DEX, and routes only to the enabled lab voice subtype. Signature and IME manifest verified. Guest selection, handoff, return and insets were untried. [Android IME switching API](https://developer.android.com/reference/android/inputmethodservice/InputMethodService#switchInputMethod(java.lang.String,%20android.view.inputmethod.InputMethodSubtype)) |

## Named batch verdict

| Check | Cases | Emulator verdict |
|---|---:|---|
| `PhoneReadyTest` | 1 | Cannot check the physical phone's state. The unchanged gate also requires FUTO selected. |
| `NormalBaselineTest` inventory hash | 1 | Untried. The `arm64-v8a` string is a synthetic hash input. |
| `NormalBaselineTest` warm-up and retained outputs | 2 | Cannot pass with the spike APK. The frozen native inventory fails before Candidate A inference. Pixel CPU parity needs the Pixel. |
| `DictionarySettingsTest` landscape sheet at large text | 1 | Untried. A guest IME could exercise Android's insets, with evidence limited to that keyboard's geometry. |
| `RotationContinuityDemoTest` | 1 | Cannot run unchanged with the stand-in. The setup and handoff require FUTO. A stand-in route for the recreated editor was untried. |
| `RotationFinishingDemoTest` | 1 | Cannot run unchanged with the stand-in. It has the same FUTO precondition. Guest rotation during the Stop wait was untried. |
| `ColdSettingsTest` | 1 | Untried. Needs a fresh guest process and the real model files for the Dictionary save preflight. |
| `HistoryProcessTest` synthetic producer | 2 | Untried. Uses a separate Android process and a synthetic recognizer. |
| `HistoryProcessTest` speech-fixture producer | 1 | Cannot pass with the spike APK. The producer warms up Candidate A and hits the frozen runtime check. |

The spike used no phone, installs or release credentials. This ADR is the sole tracked change.
