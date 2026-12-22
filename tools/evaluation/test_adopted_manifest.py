import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from evaluation import adopted_manifest

GOLDEN = Path(__file__).resolve().parents[2] / 'app/src/test/golden/manifest'
FIXTURE = GOLDEN / 'adopted.json'
CASES = GOLDEN / 'admission.json'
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

    def test_the_shared_admission_cases_hold_here(self):
        for case in json.loads(CASES.read_text()):
            with self.subTest(case['set']):
                variant = json.loads(json.dumps(VARIANT))
                for key, value in case['set'].items():
                    section, _, leaf = key.rpartition('.')
                    (variant.setdefault(section, {}) if section else variant)[leaf] = value
                code, out, err = self.run_command(**variant)
                if 'refusal' in case:
                    self.assertEqual((1, ''), (code, out))
                    self.assertIn(case['refusal'], err)
                else:
                    self.assertEqual((0, ''), (code, err))

    def test_refuses_a_model_folder_the_variant_does_not_name(self):
        code, out, err = self.run_command(model='parakeet-v3-int8')
        self.assertEqual((1, ''), (code, out))
        self.assertIn('variant model parakeet-v3-int8 does not match folder parakeet-v3-fp32', err)

    def test_the_description_is_the_variants_or_empty(self):
        self.assertEqual('', json.loads(self.run_command()[1])['variant']['description'])
        code, out, _ = self.run_command(description='beam 4, chunks of 5 s')
        self.assertEqual((0, 'beam 4, chunks of 5 s'), (code, json.loads(out)['variant']['description']))


if __name__ == '__main__':
    unittest.main()
