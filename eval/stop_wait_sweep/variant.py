#!/usr/bin/env python3
import json

SCHEMA = 4
FAMILIES = ("parakeet",)
FEEDS = (640, 512, 800)

DEFAULT = {
    "schema": SCHEMA,
    "runtime": {"model_arena": True, "model_pattern": True, "lid_arena": True, "lid_pattern": True, "profile": False},
    "name": "baseline",
    "description": "app 0.2.2 as shipped: Parakeet v3 MatMul-only INT8, greedy, chunks of 20 s at pauses",
    "family": "parakeet",
    "model": "parakeet-v3-matmul8",
    "threads": 4,
    "decoding": {"method": "greedy_search", "max_active_paths": 4, "blank_penalty": 0.0},
    "whisper": {"language": "", "tail_paddings": -1},
    "qwen3": {"max_total_len": 1024, "max_new_tokens": 256},
    "cohere": {"language": "", "use_punct": True, "use_itn": True},
    "lid": {"model": "", "probe_seconds": 0.0, "fallback": "en"},
    "hotwords": {"file": "", "score": 1.5},
    "cutting": {"min_chunk_s": 20.0, "pad_s": 0.4, "min_silence_s": 0.8, "min_speech_s": 0.25,
                "vad_max_speech_s": 20.0, "max_chunk_s": 0.0},
    "post": {"swiss_ss": True, "seam_capitalize": False, "skip_silent_chunks": False},
}

_TYPES = {
    "runtime.model_arena": bool, "runtime.model_pattern": bool, "runtime.lid_arena": bool, "runtime.lid_pattern": bool, "runtime.profile": bool,
    "schema": int, "name": str, "description": str, "family": str, "model": str, "threads": int,
    "decoding.method": str, "decoding.max_active_paths": int, "decoding.blank_penalty": float,
    "whisper.language": str, "whisper.tail_paddings": int,
    "qwen3.max_total_len": int, "qwen3.max_new_tokens": int,
    "cohere.language": str, "cohere.use_punct": bool, "cohere.use_itn": bool,
    "lid.model": str, "lid.probe_seconds": float, "lid.fallback": str,
    "hotwords.file": str, "hotwords.score": float,
    "cutting.min_chunk_s": float, "cutting.pad_s": float, "cutting.min_silence_s": float,
    "cutting.min_speech_s": float, "cutting.vad_max_speech_s": float, "cutting.max_chunk_s": float,
    "post.swiss_ss": bool, "post.seam_capitalize": bool, "post.skip_silent_chunks": bool,
}


class VariantError(ValueError):
    pass


def _flat(d, prefix=""):
    for k, v in d.items():
        key = prefix + k
        if isinstance(v, dict):
            yield from _flat(v, key + ".")
        else:
            yield key, v


def load(path):
    with open(path, encoding="utf-8") as f:
        return validate(json.load(f))


def validate(v):
    if not isinstance(v, dict):
        raise VariantError("variant must be a JSON object")
    for section in ("runtime", "decoding", "whisper", "qwen3", "cohere", "lid", "hotwords", "cutting", "post"):
        if section in v and not isinstance(v[section], dict):
            raise VariantError(f"{section} must be an object")
    given = dict(_flat(v))
    unknown = sorted(set(given) - set(_TYPES))
    if unknown:
        raise VariantError("unknown keys (the schema is closed): " + ", ".join(unknown))
    out = json.loads(json.dumps(DEFAULT))
    for key, val in given.items():
        want = _TYPES[key]
        if want is float and isinstance(val, int) and not isinstance(val, bool):
            val = float(val)
        if type(val) is not want:
            raise VariantError(f"{key}: expected {want.__name__}, got {type(val).__name__}")
        section, _, leaf = key.rpartition(".")
        (out[section] if section else out)[leaf] = val
    if out["schema"] not in (1, 2, 3, SCHEMA):
        raise VariantError(f"schema {out['schema']} not supported, this runner knows {SCHEMA}")
    out["schema"] = SCHEMA
    if out["family"] not in FAMILIES:
        raise VariantError(f"family must be one of {FAMILIES}")
    if not out["name"] or any(c in out["name"] for c in " /\\\t\n"):
        raise VariantError("name must be a single token without spaces or slashes")
    if not 1 <= out["threads"] <= 8:
        raise VariantError("threads must be 1..8")
    for section in ("whisper", "qwen3", "cohere", "lid"):
        if out[section] != DEFAULT[section]:
            raise VariantError(f"{section}: only historical defaults are supported")
    d = out["decoding"]
    if d["method"] not in ("greedy_search", "modified_beam_search"):
        raise VariantError("decoding.method must be greedy_search or modified_beam_search")
    if not 1 <= d["max_active_paths"] <= 32:
        raise VariantError("decoding.max_active_paths must be 1..32")
    c = out["cutting"]
    for k in ("min_chunk_s", "pad_s", "min_silence_s", "min_speech_s", "vad_max_speech_s", "max_chunk_s"):
        if c[k] < 0:
            raise VariantError(f"cutting.{k} must not be negative")
    if c["max_chunk_s"] and c["max_chunk_s"] < c["min_chunk_s"]:
        raise VariantError("cutting.max_chunk_s must be 0 or at least min_chunk_s")
    fam = out["family"]
    h = out["hotwords"]
    if h["file"]:
        if any(ch in h["file"] for ch in "/\\") or not h["file"].endswith(".txt"):
            raise VariantError("hotwords.file is a plain file name ending in .txt, read from corpus/lab/ and files/lab/")
        if fam == "parakeet" and d["method"] != "modified_beam_search":
            raise VariantError("parakeet hotwords need decoding.method modified_beam_search")
        if not 0 < h["score"] <= 10:
            raise VariantError("hotwords.score must be in (0, 10]")
    return out


def strings(v):
    return [val for _, val in _flat(v) if isinstance(val, str)]


def is_dictionary(v):
    return bool(v["hotwords"]["file"])


def normalize(source, target):
    value = load(source)
    with open(target, "w", encoding="utf-8") as f:
        json.dump(value, f, indent=2, sort_keys=True)
        f.write("\n")
    return value


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 4 and sys.argv[1] == "normalize":
        normalize(sys.argv[2], sys.argv[3]); print("normalized", sys.argv[3]); sys.exit(0)
    if len(sys.argv) < 2:
        print("usage: variant.py FILE...  |  variant.py normalize IN.json OUT.json"); sys.exit(2)
    for p in sys.argv[1:]:
        try:
            load(p); print("ok", p)
        except VariantError as e:
            print("INVALID", p, e); sys.exit(1)
