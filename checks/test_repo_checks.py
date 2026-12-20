from pathlib import Path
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


if __name__ == '__main__':
    unittest.main()
