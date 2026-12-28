import contextlib
import io
import unittest

import kotlin_source


class CodeTests(unittest.TestCase):
    def test_comments_go_lines_and_strings_stay(self):
        source = ('val a = 1 // ProcessBuilder\n'
                  '/* UiDevice\n   exec( */ val b = "http://x"\n'
                  'val c = "a//b"\n')
        self.assertEqual('val a = 1 \n' + ' ' * 11 + '\n' + ' ' * 11 + ' val b = "http://x"\nval c = "a//b"\n',
                         kotlin_source.code(source))

class GuardRunTests(unittest.TestCase):
    def run_guard(self, found):
        out, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errors):
            code = kotlin_source.run_guard('some', 'A rule.', lambda: found, arguments=[])
        return code, out.getvalue(), errors.getvalue()

    def test_a_guard_passes_with_one_line_and_fails_with_its_problems(self):
        self.assertEqual((0, 'some guard: ok\n', ''), self.run_guard([]))
        self.assertEqual((1, '', 'a.kt:1: x\nb.kt:2: y\n'), self.run_guard(['a.kt:1: x', 'b.kt:2: y']))


if __name__ == '__main__':
    unittest.main()
