import json
import tempfile
import unittest
from pathlib import Path

from stop_wait_sweep import runtime_config

from stop_wait_sweep.variant import VariantError, normalize, validate


class VariantTest(unittest.TestCase):
    def test_ended_model_families_are_rejected(self):
        for family in ("whisper", "qwen3", "canary", "cohere"):
            with self.subTest(family=family), self.assertRaises(VariantError):
                validate({"family": family})

    def test_legacy_sections_accept_only_historical_defaults(self):
        for section, value in [('whisper', {'language': 'en'}), ('qwen3', {'max_new_tokens': 512}),
                               ('cohere', {'use_itn': False}), ('lid', {'model': 'other'})]:
            with self.subTest(section=section), self.assertRaises(VariantError):
                validate({section: value})

    def test_normalize_stages_explicit_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory) / 'in.json', Path(directory) / 'out.json'
            source.write_text(json.dumps({'schema': 3, 'name': 'gate', 'model': 'parakeet-v3-fp32'}))
            normalize(source, target)
            staged = json.loads(target.read_text())
            self.assertIs(False, staged['runtime']['profile'])
            self.assertEqual('parakeet-v3-fp32', staged['model'])

    def test_cpu_runtime_session_options_and_profile_destination(self):
        variant = validate({'runtime': {'model_arena': False}})
        options = Path(runtime_config.provider(variant)[4:]).read_text()
        self.assertIn('EnableCpuMemArena=0', options)
        self.assertIn('EnableMemPattern=1', options)
        self.assertEqual(runtime_config.provider(variant, 'lid'), 'cpu')
        variant = validate({'runtime': {'profile': True}})
        with self.assertRaises(ValueError):
            runtime_config.provider(variant)
        with tempfile.TemporaryDirectory() as directory:
            model = Path(runtime_config.provider(variant, profile_dir=directory)[4:]).read_text()
            lid = Path(runtime_config.provider(variant, 'lid', directory)[4:]).read_text()
            self.assertIn('/model', model)
            self.assertIn('/lid', lid)

    def test_runtime_settings_are_strict(self):
        for setting in ({'model_arena': 0}, {'unknown': False}, {'encoder_provider': 'cpu'}, {'placement_log': False}):
            with self.subTest(setting=setting), self.assertRaises(VariantError):
                validate({'runtime': setting})

    def test_webgpu_is_rejected(self):
        with self.assertRaises(VariantError):
            validate({"runtime": {"encoder_provider": "webgpu"}})
