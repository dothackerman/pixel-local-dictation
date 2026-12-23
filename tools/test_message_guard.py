from pathlib import Path
import tempfile
import unittest

import message_guard

SOURCE = 'app/src/main/kotlin/ch/og/dictation/A.kt'
NOT_FIXED = {
    'interpolation': '"could not insert $text"',
    'concatenation': '"could not insert " + text',
    'a variable': 'text',
    'a function result': 'describe()',
}
THROWN = ['throw IllegalStateException({})', 'throw java.io.IOException({}, failure)']
CHECKS = ['error({})', 'kotlin.error({})']
LAZY = ['require', 'check', 'requireNotNull', 'checkNotNull', 'assert']
ALLOWED = {
    'fixed text': ['throw IllegalStateException("capture still owned")', 'error("Cannot read history")',
                   'require(ids) { "no ids" }', 'check(ok, { "not ready" })', 'requireNotNull(x, lazyMessage = { "none" })',
                   'checkNotNull(x) { "a price of 5$ in text" }', 'error("an escaped \\$name and \\"quotes\\"")'],
    'fixed multi-line or raw text': ['error("""first\nsecond \\d+ "quoted" """)',
                                     'error("""\n    first\n    second\n""".trimIndent())',
                                     'require(ok) {\n    """\n    |first\n    """.trimMargin()\n}'],
    'no message': ['throw IOException()', 'require(ok)', 'check(ready.renameTo(file))', 'requireNotNull(terminal)',
                   'class Lost : Exception()'],
    'rethrow of a caught exception': ['try { run() } catch (e: IOException) { throw e }',
                                      'catch (failure: Throwable) { if (!capturing) break else throw failure }'],
    'a caught exception as cause beside fixed text': [
        'catch (e: Exception) { throw IllegalStateException("cannot load", e) }',
        'catch (e: Exception) { throw AssertionError("cannot load", cause = e) }',
        'throw IOException("cannot load",\n    failure,\n)'],
    'other code with these names': ['fun check(committed: String, before: CharSequence?, after: Int?): Check = Ok',
                                    'val first = check(committed, before, extractedBefore, null)',
                                    'radio.check(chosen) { redraw() }', 'val kind = IOException::class.java',
                                    'showError(text)', 'fun onError(reason: String) = Unit',
                                    '// throw IllegalStateException(text)\n/* error(text) /* nested */ error(text) */',
                                    'val help = "call error(text) or ${x}"'],
}


class GuardTests(unittest.TestCase):
    def found(self, code, source=SOURCE):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / source
            path.parent.mkdir(parents=True)
            path.write_text('package x\n' + code + '\n')
            return message_guard.problems(directory)

    def refused(self, line, source=SOURCE):
        with self.subTest(line=line, source=source):
            self.assertEqual([f'{source}:2: message not fixed text: {line}'], self.found(line, source))

    def refused_in_every_form(self, call):
        for form, message in NOT_FIXED.items():
            with self.subTest(form):
                self.refused(call.format(message))

    def test_a_thrown_exception_takes_only_fixed_text(self):
        for call in THROWN:
            self.refused_in_every_form(call)

    def test_error_takes_only_fixed_text(self):
        for call in CHECKS:
            self.refused_in_every_form(call)

    def test_require_check_and_the_not_null_forms_take_only_fixed_text(self):
        for name in LAZY:
            self.refused_in_every_form(name + '(value) {{ {} }}')
            self.refused_in_every_form(name + '(value, {{ {} }})')
            self.refused(name + '(value, lazyMessage)')
            self.refused(name + '(value, ::describe)')

    def test_fixed_text_and_the_forms_that_carry_none_pass(self):
        for form, lines in ALLOWED.items():
            for line in lines:
                with self.subTest(form, line=line):
                    self.assertEqual([], self.found(line))

    def test_a_todo_reason_is_fixed_text_or_absent(self):
        self.refused_in_every_form('TODO({})')
        self.assertEqual([], self.found('fun a() = TODO()\nfun b() = TODO("not written")'))

    def test_an_exception_of_our_own_cannot_take_its_message_from_the_caller(self):
        for line in ('class Lost(what: String) : Exception(what)',
                     'class Lost(what: String) : RuntimeException("lost $what")',
                     'object : IOException(text) {}',
                     'class Lost : Exception { constructor(what: String) : super(what) }',
                     'class Lost(override val message: String) : Exception()',
                     'class Lost(val what: String) : Exception() { override fun toString() = what }'):
            self.refused(line)

    def test_an_exception_of_our_own_is_checked_where_it_is_thrown_whatever_its_name(self):
        declared = ('class Lost(reason: String = "lost") : IllegalStateException("lost")\n'
                    'class Gone : Lost()\nthrow Gone(text)')
        self.assertEqual([f'{SOURCE}:4: message not fixed text: throw Gone(text)'], self.found(declared))
        self.refused('throw Unheard(text)')
        self.assertEqual([], self.found('class Lost : Exception("lost")\nthrow Lost()'))

    def test_a_reference_that_passes_a_message_in_is_refused(self):
        for line in ('value.orElseThrow(::IllegalStateException)', 'reasons.forEach(::error)'):
            self.refused(line)

    def test_java_sources_and_every_app_source_set_are_checked(self):
        for source in ('app/src/release/kotlin/ch/og/dictation/A.kt', 'app/src/benchmark/kotlin/ch/og/dictation/probe/A.kt',
                       'app/src/debug/java/ch/og/dictation/A.java'):
            self.refused('throw new IllegalStateException("lost " + what);', source)
        for source in ('app/src/test/kotlin/ch/og/dictation/ATest.kt', 'app/src/testBenchmark/kotlin/ch/og/dictation/ATest.kt',
                       'app/src/androidTest/kotlin/ch/og/dictation/ATest.kt'):
            self.assertEqual([], self.found('error(text)', source))

    def test_this_tree_passes(self):
        self.assertEqual([], message_guard.problems())


if __name__ == '__main__':
    unittest.main()
