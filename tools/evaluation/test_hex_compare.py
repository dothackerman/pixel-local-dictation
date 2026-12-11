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


STDERR = "whisper_print_timings:     load time =   100.00 ms\nwhisper_print_timings:    total time =   850.00 ms\n"


class FakeCli:
    def __init__(self, texts, exit=0):
        self.texts, self.exit, self.calls = texts, exit, []

    def __call__(self, cmd, capture_output, text):
        self.calls.append(cmd)
        return SimpleNamespace(returncode=self.exit, stdout="\n " + self.texts[os.path.basename(cmd[4])] + "\n",
                               stderr=STDERR)


def whisper_args(d, sub, **kw):
    base = dict(dir=os.path.join(d, sub), out=os.path.join(d, "hex.json"), cli="whisper-cli", model="small.bin",
                threads=4, takes=None, language=None, limit=0)
    base.update(kw)
    return SimpleNamespace(**base)


class HexCompareTests(unittest.TestCase):
    def test_audio_ctx_matches_hex_android(self):
        self.assertEqual(hex_compare.audio_ctx(2.0), 320)    # 100 frames of speech + 192, rounded up to 64
        self.assertEqual(hex_compare.audio_ctx(8.0), 512)    # capped at the measured 512
        self.assertEqual(hex_compare.audio_ctx(10.0), 1152)  # 500 + 640, rounded up to 64
        self.assertIsNone(hex_compare.audio_ctx(20.0))       # full window

    def test_whisper_uses_hex_settings_and_excludes_load_time(self):
        with tempfile.TemporaryDirectory() as d:
            write_wav(os.path.join(d, "g", "en", "e1.wav"), 2.0)
            write_wav(os.path.join(d, "g", "de", "d1.wav"))
            cli = FakeCli({"e1.wav": "hello", "d1.wav": "hallo"})
            args = whisper_args(d, "g")
            hex_compare.whisper(args, call=cli)
            out = json.load(open(args.out))
        self.assertEqual([t["text"] for t in out["takes"]], ["hallo", "hello"])
        self.assertAlmostEqual(out["takes"][1]["seconds"], 0.75)
        en = cli.calls[1]
        self.assertEqual(en[5:], ["-l", "en", "-t", "4", "-bo", "1", "-nf", "-sns", "-nt", "-ac", "320"])

    def test_whisper_reads_language_from_takes_json(self):
        with tempfile.TemporaryDirectory() as d:
            write_wav(os.path.join(d, "b", "t1.wav"))
            with open(os.path.join(d, "takes.json"), "w") as f:
                json.dump({"t1.wav": "de3"}, f)
            cli = FakeCli({"t1.wav": "x"})
            hex_compare.whisper(whisper_args(d, "b", takes=os.path.join(d, "takes.json")), call=cli)
        self.assertEqual(cli.calls[0][5:7], ["-l", "de"])

    def test_failed_decodes_are_kept_apart_and_block_scoring(self):
        with tempfile.TemporaryDirectory() as d:
            write_wav(os.path.join(d, "g", "en", "c1.wav"))
            args = whisper_args(d, "g")
            hex_compare.whisper(args, call=FakeCli({"c1.wav": ""}, exit=1))
            out = json.load(open(args.out))
            self.assertEqual((len(out["takes"]), len(out["failed"])), (0, 1))
            with self.assertRaises(SystemExit):
                hex_compare.load_other(args.out)

    def test_guard_scores_both_engines_with_project_normalisation(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "refs.tsv"), "w") as f:
                f.write("id\tlang\tseconds\tref\nc1\ten\t2\tthe two cats sat\n")
            json.dump({"guard": [{"id": "c1", "text": "The 2 cats sat.", "decodeSeconds": 0.2, "audioSeconds": 2}]},
                      open(os.path.join(d, "ours.json"), "w"))
            json.dump({"takes": [{"file": "en/c1.wav", "text": "the cat sat", "seconds": 0.4, "audioSeconds": 2}]},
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
