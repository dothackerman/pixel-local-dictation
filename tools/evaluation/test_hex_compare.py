from contextlib import redirect_stdout
import io
import json
import os
import tempfile
import unittest
import wave
from types import SimpleNamespace

from evaluation import hex_compare


def write_wav(path, seconds=1.0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(b"\0\0" * int(16000 * seconds))


class FakeHex:
    def __init__(self, texts):
        self.texts, self.calls = texts, []

    def __call__(self, cmd, capture_output, text):
        self.calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout=self.texts[os.path.basename(cmd[2])] + "\n", stderr="")


class HexCompareTests(unittest.TestCase):
    def test_run_picks_model_per_language_and_warms_each_once(self):
        with tempfile.TemporaryDirectory() as d:
            write_wav(os.path.join(d, "g", "en", "e1.wav"), 2.0)
            write_wav(os.path.join(d, "g", "de", "d1.wav"))
            fake = FakeHex({"e1.wav": "hello", "d1.wav": "hallo"})
            ticks = iter(range(100))
            args = SimpleNamespace(dir=os.path.join(d, "g"), out=os.path.join(d, "hex.json"), hex="hex",
                                   model=["de=whisper_large_v3_turbo"], language=None, limit=0, takes=None)
            hex_compare.run(args, call=fake, clock=lambda: next(ticks))
            out = json.load(open(args.out))
        self.assertEqual(len(out["warmup"]), 2)
        self.assertEqual([t["text"] for t in out["takes"]], ["hallo", "hello"])
        self.assertEqual(out["takes"][1]["audioSeconds"], 2.0)
        self.assertEqual(out["takes"][1]["wallSeconds"], 1)
        de = [c for c in fake.calls if c[2].endswith("d1.wav")][0]
        self.assertEqual(de[3:], ["--model", "whisper_large_v3_turbo", "--language", "de"])

    def test_run_reads_language_from_takes_json(self):
        with tempfile.TemporaryDirectory() as d:
            write_wav(os.path.join(d, "b", "t1.wav"))
            with open(os.path.join(d, "takes.json"), "w") as f:
                json.dump({"t1.wav": "de3"}, f)
            fake = FakeHex({"t1.wav": "x"})
            args = SimpleNamespace(dir=os.path.join(d, "b"), out=os.path.join(d, "hex.json"), hex="hex", model=[],
                                   language=None, limit=0, takes=os.path.join(d, "takes.json"))
            hex_compare.run(args, call=fake)
        self.assertEqual(fake.calls[-1][3:], ["--model", "parakeet_v3", "--language", "de"])

    def test_guard_scores_both_engines_with_project_normalisation(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "refs.tsv"), "w") as f:
                f.write("id\tlang\tseconds\tref\nc1\ten\t2\tthe two cats sat\n")
            json.dump({"guard": [{"id": "c1", "text": "The 2 cats sat.", "decodeSeconds": 0.2, "audioSeconds": 2}]},
                      open(os.path.join(d, "ours.json"), "w"))
            json.dump({"takes": [{"file": "en/c1.wav", "text": "the cat sat", "wallSeconds": 0.4, "audioSeconds": 2}]},
                      open(os.path.join(d, "hex.json"), "w"))
            buf = io.StringIO()
            with redirect_stdout(buf):
                hex_compare.guard(SimpleNamespace(guard=d, ours=os.path.join(d, "ours.json"),
                                                  hex=os.path.join(d, "hex.json")))
        text = buf.getvalue()
        self.assertIn("en ours  WER    0/4", text)
        self.assertIn("en hex   WER    2/4", text)
        self.assertIn("ours 1, hex 0, equal 0", text)


if __name__ == "__main__":
    unittest.main()
