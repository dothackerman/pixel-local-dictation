# ADR-024 — Phone access: one app-scoped module, sandbox as the boundary

2026-10-21 · Accepted by the owner. Supersedes ADR-009; amended by ADR-029.

## Context

The earlier protected wrapper mixed experiment rules with the security boundary. Scientific changes required manual wrapper installation, and a failed invariant could block recovery. The owner wanted a smaller boundary without giving agents raw device access.

## Decision

`tools/phone` is the sole app-scoped device interface. Its commands use fixed templates and validated path components. The sandbox is the boundary; hooks provide fast failures. Experiment schemas and scoring stay in host tools, outside the wrapper. `phone help` is the authoritative interface and operating guide. Output is JSON, also retained in `corpus/lab/last.json`; policy refusals and device failures have distinct exit statuses.

The release and lab apps have separate packages and storage (ADR-029). Device data verbs access only lab test data. Release installation requires a marked APK; installing a release other than the installed one requires `--promote`. The wrapper checks APK package, signer, permissions, instrumentation target and matching build markers; it refuses network permissions. It checks the permitted device and protects active dictation. Lab measurement runs are restricted to the lab-run package. Push preserves the kept model unless explicitly instructed otherwise and deletes absent test output; pulled archives are validated. One lock in the main checkout serializes phone calls from all checkouts.

`install`, `stop` and `uninstall` require approval; other verbs do not. Uninstall is limited to the lab app and test packages. The owner performs device settings and keyboard changes. Private recordings and test output remain in gitignored `corpus/`.

The installed wrapper, not the worktree file, runs through the protected main-checkout shim. Agents may edit the wrapper and tests on a branch; the owner installs changes with `bash tools/gate/apply.sh` in the main checkout. The installer requires the marker guard. The shim must run alone on its command line. The shared guard blocks direct device tools and Gradle device tasks and protects the installed harness and instructions. The sandbox protects those paths and the device tooling; `AGENTS.md` and `phone help` contain operating guidance.

## Consequences

Scientific changes remain host-tool changes; wrapper changes need one owner installation. The separate lab package prevents tests reaching release data, while device access remains limited by the wrapper and sandbox. The sandbox must function for this boundary to hold.

## Considered options

- Whole-file proposals for every wrapper change: rejected because routine scientific work was delayed by repeated reviews and installation.
- Comparing the wrapper to a writable local branch: rejected because an agent could change both copies.
- Anchoring to a remote branch: rejected because every wrapper edit would require a merge.
- Hash-pinning experiment rules in the wrapper: rejected because evidence integrity belongs with results and their host tools.
- Approval for every device command: rejected because routine approvals did not discriminate risk.
- Raw device tools for agents: rejected because they bypass app scope.
