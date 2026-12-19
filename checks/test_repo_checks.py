import json
from pathlib import Path
import shutil
import tempfile
import unittest

import repo_checks


class RepositoryTests(unittest.TestCase):
    def test_no_broken_relative_markdown_links(self):
        self.assertEqual([], repo_checks.broken_links())

    def test_no_research_report_folders(self):
        self.assertEqual([], repo_checks.research_problems())


class KotlinCommentTests(unittest.TestCase):
    def test_raw_quote_run_identifier_and_script_shebang(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'sample.kts').write_text('#!/usr/bin/env -S kotlin "arg"\nval text = """one quote"""" // comment\nval `quote " inside identifier` = 1 // comment\n')
            self.assertEqual(['sample.kts:2: Kotlin comment', 'sample.kts:3: Kotlin comment'],
                             repo_checks.kotlin_comment_problems(root, ['sample.kts']))

    def test_comments_and_literals(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'sample.kt').write_text('val s = "https://x/*x*/"\nval r = """// raw /* raw */"""\n// line\n/* block */\n/** doc */\n')
            self.assertEqual(['sample.kt:3: Kotlin comment', 'sample.kt:4: Kotlin comment',
                              'sample.kt:5: Kotlin comment'],
                             repo_checks.kotlin_comment_problems(root, ['sample.kt']))

    def test_interpolation_contains_code_and_nested_strings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'build.gradle.kts').write_text('val x = "${f("// literal", /* comment */ 1)}"\n')
            self.assertEqual(['build.gradle.kts:1: Kotlin comment'],
                             repo_checks.kotlin_comment_problems(root, ['build.gradle.kts']))

    def test_repository_has_no_kotlin_comments(self):
        self.assertEqual([], repo_checks.kotlin_comment_problems())


class PythonCommentTests(unittest.TestCase):
    def test_utf8_bom_and_second_line_shebang(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'sample.py').write_bytes(b'\xef\xbb\xbfx = 1\n#! comment\n')
            self.assertEqual(['sample.py:2: Python comment'], repo_checks.python_comment_problems(root, ['sample.py']))

    def test_repository_has_no_python_comments_or_docstrings(self):
        self.assertEqual([], repo_checks.python_comment_problems())

    def test_comments_docstrings_and_literals(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'sample.py').write_text(
                '#!/usr/bin/env python3\n"module doc"\nx = "# literal"  # comment\n'
                'class C:\n    "class doc"\n    def f(self):\n        "function doc"\n        return "value"\n')
            self.assertEqual(['sample.py:2: Python docstring', 'sample.py:3: Python comment',
                              'sample.py:5: Python docstring', 'sample.py:7: Python docstring'],
                             repo_checks.python_comment_problems(root, ['sample.py']))

    def test_extensionless_python_and_async_docstring(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'phone').write_text('#!/usr/bin/env -S python3 -I\nasync def run():\n    "doc"\n')
            self.assertEqual(['phone:3: Python docstring'],
                             repo_checks.python_comment_problems(root, ['phone']))


class LinkCheckTests(unittest.TestCase):
    def test_reports_missing_target_and_ignores_code_urls_and_anchors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'docs').mkdir()
            (root / 'docs/a.md').write_text('ok')
            (root / 'README.md').write_text(
                '[a](docs/a.md#part) [web](https://x.org/y) [top](#top) `[no](gone.md)`\n'
                '```\n[fenced](gone.md)\n```\n[bad](docs/b.md)\n')
            self.assertEqual(['README.md:5: broken link docs/b.md'],
                             repo_checks.broken_links(root, ['README.md']))

    def test_the_instruction_source_links_from_the_checkout_root_where_it_is_installed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'docs').mkdir()
            (root / 'tools/gate').mkdir(parents=True)
            (root / 'docs/a.md').write_text('ok')
            (root / 'tools/gate/AGENTS.md').write_text('[a](docs/a.md) [gate](tools/gate/)\n[bad](../../docs/a.md)\n')
            self.assertEqual(['tools/gate/AGENTS.md:2: broken link ../../docs/a.md'],
                             repo_checks.broken_links(root, ['tools/gate/AGENTS.md']))


class ResearchCheckTests(unittest.TestCase):
    def test_recreated_research_folder_fails_even_when_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'docs/research').mkdir(parents=True)
            self.assertEqual(['docs/research: research report folder'], repo_checks.research_problems(root, []))

    def test_research_report_folder_fails_outside_docs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / 'tools/research-reports'
            folder.mkdir(parents=True)
            (folder / 'findings.md').write_text('findings')
            self.assertEqual(['tools/research-reports: research report folder'],
                             repo_checks.research_problems(root, ['tools/research-reports/findings.md']))


class SkillCheckTests(unittest.TestCase):
    def layout(self, root):
        (root / '.agents/skills/tdd').mkdir(parents=True)
        (root / '.agents/skills/tdd/SKILL.md').write_text('---\nname: tdd\ndisable-model-invocation: true\n---\n')
        (root / '.agents/skills/tdd/agents').mkdir()
        (root / '.agents/skills/tdd/agents/openai.yaml').write_text('policy:\n  allow_implicit_invocation: false\n')
        (root / '.claude/skills').mkdir(parents=True)
        (root / '.claude/skills/tdd').symlink_to('../../.agents/skills/tdd')
        codex = root / '.agents/skills/impeccable'
        (codex / 'agents').mkdir(parents=True)
        (codex / 'SKILL.md').write_text('---\nname: impeccable\nmetadata:\n  version: 4.8.0\n---\n')
        (codex / 'agents/openai.yaml').write_text('policy:\n  allow_implicit_invocation: false\n')
        claude = root / '.claude/skills/impeccable'
        claude.mkdir()
        (claude / 'SKILL.md').write_text('---\nname: impeccable\ndisable-model-invocation: true\nversion: 4.8.0\n---\n')
        (root / 'skills-lock.json').write_text(json.dumps({'skills': {'tdd': {}}}))

    def test_valid_layout_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            self.layout(Path(directory))
            self.assertEqual([], repo_checks.skill_problems(directory))

    def test_impeccable_requires_its_own_claude_install(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.layout(root)
            claude = root / '.claude/skills/impeccable'
            shutil.rmtree(claude)
            claude.symlink_to('../../.agents/skills/impeccable')
            self.assertIn('.claude/skills/impeccable: missing separate installer copy',
                          repo_checks.skill_problems(root))

    def test_impeccable_policies_are_checked_in_their_respective_installs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.layout(root)
            (root / '.claude/skills/impeccable/SKILL.md').write_text('---\nname: impeccable\nversion: 4.8.0\n---\n')
            (root / '.agents/skills/impeccable/agents/openai.yaml').write_text(
                'policy:\n  allow_implicit_invocation: true\n')
            self.assertEqual([
                '.claude/skills/impeccable/SKILL.md: set disable-model-invocation: true',
                '.agents/skills/impeccable/agents/openai.yaml: set policy.allow_implicit_invocation: false',
            ], repo_checks.skill_problems(root))

    def test_shared_skill_missing_from_lock_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.layout(root)
            (root / '.agents/skills/stray').mkdir()
            (root / '.agents/skills/stray/SKILL.md').write_text('---\nname: stray\n---\n')
            self.assertIn('.agents/skills/stray: missing skills-lock.json entry',
                          repo_checks.skill_problems(root))

    def test_copied_and_unlocked_claude_skills_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.layout(root)
            (root / '.claude/skills/tdd').unlink()
            (root / '.claude/skills/tdd').mkdir()
            (root / '.claude/skills/stray').symlink_to('../../.agents/skills/tdd')
            problems = repo_checks.skill_problems(root)
            self.assertIn('.claude/skills/tdd: must be a symlink to .agents/skills/tdd', problems)
            self.assertIn('.claude/skills/stray: missing skills-lock.json entry', problems)

    def test_link_to_the_wrong_skill_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.layout(root)
            (root / '.claude/skills/tdd').unlink()
            (root / '.claude/skills/tdd').symlink_to('../../.agents/skills')
            self.assertIn('.claude/skills/tdd: symlink does not resolve to .agents/skills/tdd',
                          repo_checks.skill_problems(root))

    def test_claude_needs_the_setting_in_frontmatter(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.layout(root)
            (root / '.agents/skills/tdd/SKILL.md').write_text('---\nname: tdd\n---\ndisable-model-invocation: true\n')
            self.assertIn('.agents/skills/tdd/SKILL.md: set disable-model-invocation: true',
                          repo_checks.skill_problems(root))

    def test_codex_needs_the_setting_in_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.layout(root)
            (root / '.agents/skills/tdd/agents/openai.yaml').write_text(
                'policy:\n  allow_implicit_invocation: true\n')
            self.assertIn('.agents/skills/tdd/agents/openai.yaml: set policy.allow_implicit_invocation: false',
                          repo_checks.skill_problems(root))

    def test_named_only_settings_must_be_booleans(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.layout(root)
            (root / '.agents/skills/tdd/SKILL.md').write_text(
                '---\nname: tdd\ndisable-model-invocation: true#string\n---\n')
            (root / '.agents/skills/tdd/agents/openai.yaml').write_text(
                'policy:\n  allow_implicit_invocation: false#string\n')
            self.assertEqual(2, len(repo_checks.skill_problems(root)))

    def test_settings_inside_a_quoted_description_do_not_count(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.layout(root)
            (root / '.agents/skills/tdd/SKILL.md').write_text(
                '---\nname: tdd\ndescription: "Example\ndisable-model-invocation: true\ntext"\n---\n')
            (root / '.agents/skills/tdd/agents/openai.yaml').write_text(
                'interface:\n  short_description: "Example\npolicy:\n  allow_implicit_invocation: false\ntext"\n')
            self.assertEqual(2, len(repo_checks.skill_problems(root)))

    def test_missing_locked_skill_and_dangling_link_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.layout(root)
            shutil.rmtree(root / '.agents/skills/tdd')
            problems = repo_checks.skill_problems(root)
            self.assertIn('.agents/skills/tdd: locked skill missing', problems)
            self.assertIn('.claude/skills/tdd: symlink does not resolve to .agents/skills/tdd', problems)


if __name__ == '__main__':
    unittest.main()
