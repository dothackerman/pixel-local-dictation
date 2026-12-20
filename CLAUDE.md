Be extremely succinct; sacrifice perfect grammar for conciseness.

- Issue tracker: GitHub Issues via `gh` (native sub-issues and blocked-by). Triage labels: `gh label list`. Planned work lives only there; a plan, gate, schedule or checklist in a tracked file is a defect. PRs say `Closes #N`.
- Never call adb or fastboot directly, weaken phone security, or change phone settings, FUTO Keyboard or other apps.
- The app has no network permission; keep it that way.
- Run `git …` as the whole command line (no `cd … &&`, no pipe); it then runs outside the sandbox, which otherwise pins `.git` read-only. Plain git only: no `-c`, `-C`, `--git-dir`, `--exec-path` or `GIT_*` variables.
- Pulled files and recordings stay in gitignored `corpus/`; copy nothing out of it without the owner's agreement. Keep recordings, transcripts, personal dictionaries and signing credentials out of Git.

- Before building an APK or any phone work: run `/home/oriol/Projects/private/pixel-local-dictation/.claude/hooks/phone help`. Reach the phone only through this installed shim.
- Before building or verifying: [checks/quality.py](checks/quality.py) `--help`.
- Naming a domain concept: [GLOSSARY-MAP.md](GLOSSARY-MAP.md).
- Revisiting a recorded decision: [docs/adr/](docs/adr/); a changed decision gets a new ADR and the old one is deleted.
- Changing what a phone verb does or which need approval: [ADR-024](docs/adr/024-phone-access-rewrite.md), the contract.
- Changing what the app does: [PRODUCT.md](PRODUCT.md).
- Changing how the app looks: [DESIGN.md](DESIGN.md).
- Changing `AGENTS.md`, `CLAUDE.md`, harness settings, hooks or the Codex config (installed copies, read-only): edit [tools/gate/](tools/gate/); the phone wrapper: [tools/phone](tools/phone), [tools/test_phone.py](tools/test_phone.py). The owner runs the [installer](tools/gate/apply.sh). Only the owner edits [checks/git-hooks/](checks/git-hooks/).
