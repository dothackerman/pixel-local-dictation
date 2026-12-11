#!/usr/bin/env python3
"""Compare this app's text and time with Hex (anoma.ly/hex) on the same WAV files.

run DIR OUT.json         on the Mac: `hex transcribe` every DIR/**/*.wav, timing each call
guard GUARD OURS HEX     WER and real-time factor on the public guard (models/guard, refs.tsv)
takes ROOT HEX           personal takes: corpus layout of score.py --corpus (takes.json, scripts/,
                         files/benchmark/<take>.json from the phone) against Hex's text

OURS is a laptop replay report (tools/experiments/pipeline.py VARIANT OUT --guard models/guard).
Scoring uses score.py's normalise/errors, so numbers count as in the project's other reports.
Times are not comparable across machines: Hex runs on the Mac, ours on the laptop or the phone.
`run` needs only the standard library, so it works from a plain checkout on the Mac.
"""
import argparse, json, os, statistics, subprocess, sys, time, wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from evaluation.score import errors, normalise  # noqa: E402

DEFAULT_MODELS = {"en": "parakeet_unified_en", "de": "parakeet_v3"}


def wav_seconds(path):
    with wave.open(path) as w:
        return w.getnframes() / w.getframerate()


def lang_of(rel, langs, scripts=None):
    """Guard files sit in <lang>/; a personal take's script id starts with its language (takes.json)."""
    if scripts and os.path.basename(rel) in scripts:
        return scripts[os.path.basename(rel)][:2]
    head = rel.split(os.sep)[0]
    return head if head in langs else None


def run(args, call=subprocess.run, clock=time.perf_counter):
    models = dict(DEFAULT_MODELS, **dict(m.split("=", 1) for m in args.model))
    files = sorted(os.path.relpath(os.path.join(d, f), args.dir)
                   for d, _, fs in os.walk(args.dir) for f in fs if f.endswith(".wav"))
    if args.limit:
        files = files[:args.limit]
    if not files:
        sys.exit(f"no .wav under {args.dir}")
    scripts = json.load(open(args.takes, encoding="utf-8")) if args.takes else None
    out = {"engine": "hex", "hex": args.hex, "models": models, "takes": []}
    language = lambda rel: lang_of(rel, models, scripts) or args.language

    def once(rel):
        lang = language(rel)
        cmd = [args.hex, "transcribe", os.path.join(args.dir, rel)]
        if lang:
            cmd += ["--model", models[lang], "--language", lang]
        t = clock()
        p = call(cmd, capture_output=True, text=True)
        wall = clock() - t
        if p.returncode != 0:
            print(f"{rel}: exit {p.returncode} {p.stderr.strip()}", file=sys.stderr)
        return {"file": rel, "lang": lang, "model": models.get(lang), "exit": p.returncode,
                "audioSeconds": wav_seconds(os.path.join(args.dir, rel)), "wallSeconds": wall,
                "text": p.stdout.strip()}

    for lang in sorted({language(f) or "" for f in files}):
        warm = next(f for f in files if (language(f) or "") == lang)
        out.setdefault("warmup", []).append(once(warm))  # loads the model; not scored
    for rel in files:
        take = once(rel)
        out["takes"].append(take)
        print(f"{rel}: {take['wallSeconds']:.2f} s", file=sys.stderr)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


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
    hex_ = {os.path.splitext(os.path.basename(t["file"]))[0]: t
            for t in json.load(open(args.hex, encoding="utf-8"))["takes"]}
    shared = sorted(set(refs) & set(ours) & set(hex_))
    missing = len(refs) - len(shared)
    rows, better = [], {}
    for cid in shared:
        lang, ref = refs[cid]
        r = normalise(ref, lang)
        e_ours = errors(r, normalise(ours[cid]["text"], lang))
        e_hex = errors(r, normalise(hex_[cid]["text"], lang))
        rows.append(("ours", lang, len(r), e_ours, ours[cid]["decodeSeconds"], ours[cid]["audioSeconds"]))
        rows.append(("hex", lang, len(r), e_hex, hex_[cid]["wallSeconds"], hex_[cid]["audioSeconds"]))
        b = better.setdefault(lang, [0, 0, 0])
        b[0 if e_ours < e_hex else 1 if e_hex < e_ours else 2] += 1
    print(f"{len(shared)} clips in all three files; {missing} reference clips skipped")
    summarise(rows)
    for lang, (o, h, tie) in sorted(better.items()):
        print(f"{lang} clips with fewer errors: ours {o}, hex {h}, equal {tie}")
    print("times: ours = laptop decode only; hex = Mac wall per CLI call. Compare WER, not seconds.")


def takes(args):
    root = args.root
    hex_ = {os.path.basename(t["file"]): t for t in json.load(open(args.hex, encoding="utf-8"))["takes"]}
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
        rows.append(("hex", lang, len(r), errors(r, normalise(h["text"], lang)), h["wallSeconds"], h["audioSeconds"]))
    if not rows:
        sys.exit("no take is in takes.json, scripts/ and the Hex report")
    summarise(rows)
    print("times: ours = phone Stop wait; hex = Mac whole-file wall. Compare WER, not seconds.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run"); r.add_argument("dir"); r.add_argument("out")
    r.add_argument("--hex", default="/Applications/Hex.app/Contents/MacOS/hex")
    r.add_argument("--model", action="append", default=[], metavar="LANG=ID",
                   help="override the model per language (default en=parakeet_unified_en, de=parakeet_v3)")
    r.add_argument("--takes", default=None, help="takes.json: language from each take's script id")
    r.add_argument("--language", default=None, help="language for WAVs with neither")
    r.add_argument("--limit", type=int, default=0, help="first N files only (smoke test)")
    g = sub.add_parser("guard"); g.add_argument("guard"); g.add_argument("ours"); g.add_argument("hex")
    t = sub.add_parser("takes"); t.add_argument("root"); t.add_argument("hex")
    a = p.parse_args(argv)
    {"run": run, "guard": guard, "takes": takes}[a.command](a)


if __name__ == "__main__":
    main()
