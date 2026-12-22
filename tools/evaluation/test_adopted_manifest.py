import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from evaluation import adopted_manifest

FIXTURE = Path(__file__).resolve().parents[2] / 'app/src/test/golden/manifest/adopted.json'
VARIANT = dict(name='beam4-chunk5', model='parakeet-v3-fp32',
               decoding=dict(method='modified_beam_search', max_active_paths=4),
               hotwords=dict(file='dictionary.txt'), cutting=dict(min_chunk_s=5), post=dict(skip_silent_chunks=True))


class AdoptedManifestTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for name in ('models/parakeet-v3-fp32/encoder.onnx', 'models/parakeet-v3-fp32/tokens.txt',
                     'silero_vad.onnx', 'dictionary.txt'):
            path = self.root / ('models/' + name if name == 'silero_vad.onnx' else name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f'synthetic {name}\n')
        with zipfile.ZipFile(self.root / 'app.apk', 'w') as archive:
            archive.writestr('lib/arm64-v8a/runtime.so', bytes([1, 2, 3]))

    def run_command(self, **changes):
        variant = self.root / 'variant.json'
        variant.write_text(json.dumps(dict(VARIANT, **changes)))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = adopted_manifest.main([str(variant), str(self.root / 'models/parakeet-v3-fp32'),
                                          str(self.root / 'app.apk'), '157',
                                          '--dictionary', str(self.root / 'dictionary.txt')])
        return code, out.getvalue(), err.getvalue()

    def test_prints_the_manifest_that_the_release_guard_test_loads(self):
        code, out, err = self.run_command()
        self.assertEqual((0, ''), (code, err))
        self.assertEqual(json.loads(FIXTURE.read_text()), json.loads(out))

    def test_a_variant_without_a_dictionary_lists_none(self):
        code, out, _ = self.run_command(decoding=dict(method='greedy_search'), hotwords=dict(file=''))
        self.assertEqual(0, code)
        self.assertNotIn('dictionary_sha256', json.loads(out))
        self.assertNotIn('dictionary.txt', json.loads(out)['artifacts'])

    def test_refuses_what_release_refuses(self):
        cases = [
            ('cutting.min_chunk_s outside 3..20', dict(cutting=dict(min_chunk_s=2))),
            ('decoding.max_active_paths outside 1..16',
             dict(decoding=dict(method='modified_beam_search', max_active_paths=17))),
            ('threads must be 1..8', dict(threads=9)),
            ('cutting.pad_s cannot be adopted', dict(cutting=dict(pad_s=0.2))),
            ('post.skip_silent_chunks cannot be adopted', dict(post=dict(skip_silent_chunks=False))),
            ('only Candidate A may carry its name', dict(name='candidate-a-beam4')),
        ]
        for reason, changes in cases:
            with self.subTest(reason):
                code, out, err = self.run_command(**changes)
                self.assertEqual((1, ''), (code, out))
                self.assertIn(reason, err)


if __name__ == '__main__':
    unittest.main()
