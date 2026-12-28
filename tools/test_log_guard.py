from pathlib import Path
import tempfile
import unittest

import log_guard

DIAGNOSTICS = 'app/src/main/kotlin/ch/og/dictation/diagnostics/Diagnostics.kt'
PLANTED = {
    'Android log': ['import android.util.Log', 'import android.util.Log as Note', 'Log.i(tag, "x")',
                    'android.util.Log.println(4, tag, "x")', 'val write = Log::e', 'android.util.Slog.w(tag, "x")',
                    'EventLog.writeEvent(1, 2)', 'java.util.logging.Logger.getLogger("x")'],
    'console output': ['println("x")', 'print("x")', 'System.out.write(1)', 'System.err.append("x")'],
    'printStackTrace': ['failure.printStackTrace()'],
}


class GuardTests(unittest.TestCase):
    def tree(self, files):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        return root

    def test_every_banned_kind_is_planted_here(self):
        self.assertEqual(set(log_guard.RULES), set(PLANTED))

    def test_each_planted_call_fails_in_every_app_source_set(self):
        for source in ('app/src/main/kotlin/ch/og/dictation/A.kt', 'app/src/release/kotlin/ch/og/dictation/A.kt',
                       'app/src/benchmark/kotlin/ch/og/dictation/probe/A.kt', 'app/src/debug/java/ch/og/dictation/A.java',
                       'app/src/benchmark/kotlin/ch/og/dictation/diagnostics/Diagnostics.kt'):
            for rule, lines in PLANTED.items():
                for line in lines:
                    with self.subTest(source=source, line=line):
                        root = self.tree({source: 'package x\n' + line + '\n'})
                        self.assertEqual([f'{source}:2: {rule}: {line}'], log_guard.problems(root))

    def test_the_diagnostics_module_comments_and_tests_are_allowed(self):
        call = 'import android.util.Log\n'
        root = self.tree({
            DIAGNOSTICS: call,
            'app/src/test/kotlin/ch/og/dictation/ATest.kt': call,
            'app/src/testBenchmark/kotlin/ch/og/dictation/ATest.kt': call,
            'app/src/androidTest/kotlin/ch/og/dictation/ATest.kt': call,
            'app/src/main/kotlin/ch/og/dictation/A.kt': ('// println is not used\n/* Log.i\n printStackTrace */\n'
                                                        'val x = Diagnostics.log(LogEvent.INPUT_START)\n'),
        })
        self.assertEqual([], log_guard.problems(root))

    def test_this_tree_passes(self):
        self.assertEqual([], log_guard.problems())


if __name__ == '__main__':
    unittest.main()
