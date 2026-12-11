#!/usr/bin/env python3
"""Compare this app's text with Hex for Android (anoma.ly/hex/android) on the same WAV files.

whisper DIR OUT.json     on the laptop: decode DIR/**/*.wav with Hex Android's default engine (Whisper small
                         Q5_1, greedy, Hex's speech-sized encoder window, language given) via whisper.cpp's
                         whisper-cli; decode time from whisper.cpp's own timings, model load excluded
guard GUARD OURS HEX     WER and real-time factor on the public guard (models/guard, refs.tsv)
takes ROOT HEX           personal takes: corpus layout of score.py --corpus (takes.json, scripts/,
                         files/benchmark/<take>.json from the phone) against Hex's text

OURS is a laptop replay report (tools/experiments/pipeline.py VARIANT OUT --guard models/guard).
Scoring uses score.py's normalise/errors, so numbers count as in the project's other reports.
Host times compare engines on one laptop only; Stop wait on the Pixel needs both apps on the phone.
Settings follow Hex's android/app/src/main/cpp/hexspeech.cpp at anomalyco/hex@dev (2026-12-11):
whisper.cpp d1be6fde, ggml-small-q5_1.bin (sha256 ae85e4a9...), no prompt, no fallback, no timestamps <= 30 s.
"""
import argparse, json, math, os, re, statistics, subprocess, sys, wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from evaluation.score import errors, normalise  # noqa: E402

LANGS = ("en", "de")
SMALL_SHA256 = "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb"
OK_EXITS = (0,)


def wav_seconds(path):
    with wave.open(path) as w:
        return w.getnframes() / w.getframerate()


def lang_of(rel, scripts=None):
    """Guard files sit in <lang>/; a personal take's script id starts with its language (takes.json)."""
    if scripts and os.path.basename(rel) in scripts:
        return scripts[os.path.basename(rel)][:2]
    head = rel.split(os.sep)[0]
    return head if head in LANGS else None


def audio_ctx(seconds):
    """Hex's encoder window for Whisper small, in 20 ms frames; None keeps the full 1500."""
    count = round(seconds * 16000)
    speech = math.ceil(count * 50.0 / 16000)
    frames = min(512, (speech + 192 + 63) // 64 * 64) if count <= 8 * 16000 else (speech + 640 + 63) // 64 * 64
    return frames if frames < 1500 else None


def ms(stderr, name):
    m = re.search(rf"{name} time =\s*([\d.]+) ms", stderr)
    return float(m.group(1)) if m else None


def whisper(args, call=subprocess.run):
    scripts = json.load(open(args.takes, encoding="utf-8")) if args.takes else None
    files = sorted(os.path.relpath(os.path.join(d, f), args.dir)
                   for d, _, fs in os.walk(args.dir) for f in fs if f.endswith(".wav"))
    if args.limit:
        files = files[:args.limit]
    if not files:
        sys.exit(f"no .wav under {args.dir}")
    out = {"engine": "hex-android-whisper-small", "cli": args.cli, "model": args.model,
           "threads": args.threads, "takes": [], "failed": []}
    for rel in files:
        lang = lang_of(rel, scripts) or args.language
        if lang is None:
            sys.exit(f"{rel}: no language (use <lang>/ folders, --takes or --language)")
        path = os.path.join(args.dir, rel)
        secs = wav_seconds(path)
        cmd = [args.cli, "-m", args.model, "-f", path, "-l", lang, "-t", str(args.threads),
               "-bo", "1", "-nf", "-sns"]
        if secs <= 30:
            cmd.append("-nt")
        ctx = audio_ctx(secs)
        if ctx:
            cmd += ["-ac", str(ctx)]
        p = call(cmd, capture_output=True, text=True)
        total, load = ms(p.stderr, "total"), ms(p.stderr, "load")
        take = {"file": rel, "lang": lang, "audioCtx": ctx, "exit": p.returncode, "audioSeconds": secs,
                "seconds": (total - load) / 1000 if total is not None and load is not None else None,
                "text": " ".join(re.sub(r"\[[\d:.]+ --> [\d:.]+\]", " ", p.stdout).split())}
        if p.returncode not in OK_EXITS:
            print(f"{rel}: exit {p.returncode} {p.stderr.strip()[-300:]}", file=sys.stderr)
            out["failed"].append(take)
            continue
        out["takes"].append(take)
        print(f"{rel}: {take['seconds'] or 0:.2f} s", file=sys.stderr)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


def load_other(path):
    """A failed decode would score as every word deleted; refuse a report that has any."""
    report = json.load(open(path, encoding="utf-8"))
    if report.get("failed"):
        sys.exit(f"{path}: {len(report['failed'])} failed decodes; rerun them before scoring")
    return report["takes"]


def summarise(rows):
    """rows: (engine, lang, ref_words, errors, seconds, audio_seconds); prints one line per engine and language."""
    groups = {}
    for engine, lang, n, e, secs, audio in rows:
        g = groups.setdefault((lang, engine), [0, 0, [], 0, 0])
        g[0] += e; g[1] += n
        if secs is not None:
            g[2].append(secs); g[3] += secs; g[4] += audio
    for (lang, engine), (e, n, secs, total, audio) in sorted(groups.items()):
        timing = (f"median {statistics.median(secs):6.2f} s  RTF {total / audio:.3f}" if secs else "no times")
        print(f"{lang} {engine:5} WER {e:4}/{n:<5} = {100 * e / n:5.1f}%   {timing}")
    return groups


def guard(args):
    with open(os.path.join(args.guard, "refs.tsv"), encoding="utf-8") as f:
        next(f)
        refs = {cid: (lang, ref) for cid, lang, _, ref in (l.rstrip("\n").split("\t") for l in f if l.strip())}
    ours = {c["id"]: c for c in json.load(open(args.ours, encoding="utf-8"))["guard"]}
    hex_ = {os.path.splitext(os.path.basename(t["file"]))[0]: t for t in load_other(args.hex)}
    shared = sorted(set(refs) & set(ours) & set(hex_))
    missing = len(refs) - len(shared)
    rows, better = [], {}
    for cid in shared:
        lang, ref = refs[cid]
        r = normalise(ref, lang)
        e_ours = errors(r, normalise(ours[cid]["text"], lang))
        e_hex = errors(r, normalise(hex_[cid]["text"], lang))
        rows.append(("ours", lang, len(r), e_ours, ours[cid]["decodeSeconds"], ours[cid]["audioSeconds"]))
        rows.append(("hex", lang, len(r), e_hex, hex_[cid]["seconds"], hex_[cid]["audioSeconds"]))
        b = better.setdefault(lang, [0, 0, 0])
        b[0 if e_ours < e_hex else 1 if e_hex < e_ours else 2] += 1
    print(f"{len(shared)} clips in all three files; {missing} reference clips skipped")
    summarise(rows)
    for lang, (o, h, tie) in sorted(better.items()):
        print(f"{lang} clips with fewer errors: ours {o}, hex {h}, equal {tie}")
    print("times: decode only, same laptop if both reports came from it; not the phone's Stop wait.")


def takes(args):
    root = args.root
    hex_ = {os.path.basename(t["file"]): t for t in load_other(args.hex)}
    rows = []
    for wav, script in sorted(json.load(open(os.path.join(root, "takes.json"))).items()):
        path = os.path.join(root, "scripts", script + ".txt")
        if not os.path.exists(path) or wav not in hex_:
            continue
        lang = script[:2]
        r = normalise(open(path, encoding="utf-8").read().strip(), lang)
        app = json.load(open(os.path.join(root, "files", "benchmark", wav[:-4] + ".json"), encoding="utf-8"))
        h = hex_[wav]
        rows.append(("ours", lang, len(r), errors(r, normalise(app.get("text") or "", lang)),
                     app.get("stopToFinalMs", 0) / 1000 if "stopToFinalMs" in app else None, h["audioSeconds"]))
        rows.append(("hex", lang, len(r), errors(r, normalise(h["text"], lang)), h["seconds"], h["audioSeconds"]))
    if not rows:
        sys.exit("no take is in takes.json, scripts/ and the Hex report")
    summarise(rows)
    print("times: ours = phone Stop wait; hex = laptop decode. Compare WER, not seconds.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    w = sub.add_parser("whisper"); w.add_argument("dir"); w.add_argument("out")
    w.add_argument("--cli", required=True, help="whisper.cpp whisper-cli built at d1be6fde")
    w.add_argument("--model", required=True, help=f"ggml-small-q5_1.bin, sha256 {SMALL_SHA256}")
    w.add_argument("--threads", type=int, default=4, help="Hex dictation uses at most 4")
    w.add_argument("--takes", default=None, help="takes.json: language from each take's script id")
    w.add_argument("--language", default=None, help="language for WAVs with neither")
    w.add_argument("--limit", type=int, default=0, help="first N files only (smoke test)")
    g = sub.add_parser("guard"); g.add_argument("guard"); g.add_argument("ours"); g.add_argument("hex")
    t = sub.add_parser("takes"); t.add_argument("root"); t.add_argument("hex")
    a = p.parse_args(argv)
    {"whisper": whisper, "guard": guard, "takes": takes}[a.command](a)


if __name__ == "__main__":
    main()
