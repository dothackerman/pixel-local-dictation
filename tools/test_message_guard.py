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

    def refused_after(self, *declarations, call):
        number = len(declarations) + 2
        with self.subTest(call=call, declarations=declarations):
            self.assertEqual([f'{SOURCE}:{number}: message not fixed text: {call}'],
                             self.found('\n'.join([*declarations, call])))

    def passes(self, *lines):
        with self.subTest(lines=lines):
            self.assertEqual([], self.found('\n'.join(lines)))

    def test_explicit_type_arguments_hide_nothing(self):
        for line in ('requireNotNull<String>(y) { x }', 'checkNotNull<Any>(y) { "a $x" }',
                     'kotlin.requireNotNull<Map<String, List<Int>>>(y, { x })', 'throw Lost<String>(x)'):
            self.refused(line)
        self.passes('requireNotNull<String>(y) { "fixed" }', 'val small = size < limit && limit > (x)')

    def test_an_alias_of_a_library_exception_or_of_a_checked_function_is_checked(self):
        self.refused_after('typealias Lost = IllegalStateException', call='val a = Lost(text)')
        self.refused_after('typealias lost<T> = java.io.IOException', call='val a = lost(text)')
        self.refused_after('import java.io.IOException as Boom', call='val a = Boom(text)')
        self.refused_after('import kotlin.error as fail', call='fail(text)')
        self.passes('typealias Lost = IllegalStateException', 'throw Lost("fixed")')

    def test_the_jdk_not_null_check_takes_only_fixed_text(self):
        for line in ('Objects.requireNonNull(y, x)', 'java.util.Objects.requireNonNull(y) { x }',
                     'requireNonNull(y, "lost $x")'):
            self.refused(line)
        self.passes('Objects.requireNonNull(y)', 'Objects.requireNonNull(y, "fixed")', 'requireNonNull(y) { "fixed" }')

    def test_named_arguments_and_a_function_of_our_own_raise_no_false_alarm(self):
        self.passes('throw IOException(message = "fixed")', 'error(message = "fixed")',
                    'require(lazyMessage = { "a" }, value = ok)', 'throw IOException(cause = e, message = "fixed")')
        self.passes('fun check(left: Int, right: Map<String, Int>) = Unit', 'val c = check(a, b)')
        for line in ('require(lazyMessage = { x }, value = ok)', 'throw IOException(message = x)',
                     'throw IOException(cause = e, message = x)'):
            self.refused(line)
        self.refused_after('fun check(left: Int, right: Int) = Unit', call='check(a, { x })')

    def test_an_exception_of_our_own_carries_any_values_beside_its_fixed_message(self):
        declared = 'class Rejected(val keys: List<String>) : IllegalArgumentException("rejected")'
        self.passes(declared, 'throw Rejected(keys)', 'val a = Rejected(unknown.toList())')
        self.passes(declared, 'class Worse(keys: List<String>) : Rejected(keys)', 'throw Worse(keys)')
        self.passes(declared, 'typealias Refused = Rejected', 'throw Refused(keys)')
        self.refused('data class Lost(val what: String) : Exception("lost")')

    def test_a_library_exception_is_checked_where_it_is_thrown_whatever_its_name(self):
        self.refused('throw Unheard(text)')
        self.passes('class Lost : Exception("lost")', 'throw Lost()')

    def test_a_property_of_our_own_exception_that_stays_out_of_the_superclass_is_accepted(self):
        declared = 'class Rejected(val detail: String) : IllegalArgumentException("rejected")'
        self.passes(declared, 'throw Rejected("no unique file: $pattern")')
        self.refused('class Rejected(val detail: String) : IllegalArgumentException(detail)')

    def test_a_fully_qualified_library_exception_is_checked_whatever_our_classes_are_called(self):
        declared = 'class TimeoutException(val after: Int = 0) : Exception("late")'
        self.refused_after(declared, call='throw java.util.concurrent.TimeoutException(t)')
        self.refused_after(declared, call='val a = java.util.concurrent.TimeoutException(t)')
        self.passes(declared, 'throw x.TimeoutException(n)', 'throw Outer.TimeoutException(n)')

    def test_every_class_header_form_still_gets_its_body_checked(self):
        for header in ('class Lost(val what: String) : Marker by marker, Exception("lost")',
                       'class Lost<T>(val what: T) : Exception("lost") where T : Any, T : Comparable<T>',
                       'class Lost @Named("a") constructor(val what: String) : Exception("lost")',
                       'class Lost @Inject(at = [1]) private constructor(val what: String) : Exception("lost")'):
            self.refused(header + ' { override val message get() = what }')
        self.passes('class Lost : Exception("lost")', 'class View(val a: Int) { override fun toString() = "$a" }')
        self.passes('val e = fail(object : Exception("lost"), x)', 'fun f(a: Int) { override(a) }')

    def test_modifiers_in_any_order_hide_no_data_exception(self):
        for line in ('data private class Lost(val a: Int) : Exception("lost")',
                     'private data class Lost(val a: Int) : Exception("lost")',
                     'data @Stable internal class Lost(val a: Int) : Exception("lost")',
                     'data object Lost : Exception("lost")'):
            self.refused(line)
        self.passes('val data = 1', 'private class Lost : Exception("lost")')

    def test_an_overridden_message_is_found_however_it_is_written(self):
        for member in ('override public val message: String get() = what',
                       'override final val message get() = what',
                       'override val `message`: String get() = what',
                       'public override fun `toString`() = what'):
            self.refused('class Lost(val what: String) : Exception("lost") { ' + member + ' }')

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
