import os
from pathlib import Path
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OLD, NEW = 'throwaway-old-71', 'throwaway-new-83'


class Signing:
    def __init__(self, base):
        self.home, self.repo = base / 'home', base / 'repo'
        self.keystore = self.home / '.keys/pixel-dictation/release.jks'
        self.values = self.repo / 'local.properties'
        self.keystore.parent.mkdir(parents=True)
        shutil.copytree(ROOT / 'tools/signing', self.repo / 'tools/signing')
        self.environment = {**os.environ, 'HOME': str(self.home)}
        made = self.java(OLD, 'keytool', '-genkeypair', '-storetype', 'PKCS12', '-keystore', self.keystore,
                         '-alias', 'dictation', '-keyalg', 'RSA', '-keysize', '2048', '-dname', 'CN=throwaway',
                         '-storepass:env', 'PASSWORD')
        assert made.returncode == 0, made.stdout + made.stderr
        self.values.write_text(self.lines(OLD))
        self.values.chmod(0o600)

    def lines(self, password):
        return (f'sdk.dir=/sdk\ndictation.keystore={self.keystore}\ndictation.keyAlias=dictation\n'
                f'dictation.keystorePassword={password}\n')

    def java(self, password, *command):
        return subprocess.run([str(part) for part in command], env={**os.environ, 'PASSWORD': password},
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def opens(self, password, keystore=None):
        return self.java(password, 'keytool', '-list', '-keystore', keystore or self.keystore,
                         '-storepass:env', 'PASSWORD').returncode == 0

    def signs(self, password, keystore=None):
        jar = self.home / 'probe.jar'
        with zipfile.ZipFile(jar, 'w') as archive:
            archive.writestr('probe.txt', 'probe')
        return self.java(password, 'jarsigner', '-keystore', keystore or self.keystore,
                         '-storepass:env', 'PASSWORD', '-keypass:env', 'PASSWORD', jar, 'dictation').returncode == 0

    def watched(self, fail_on=''):
        shim = self.home / 'bin/keytool'
        shim.parent.mkdir(exist_ok=True)
        shim.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{self.home}/argv.log"\n'
                        f'[ "$1" = "{fail_on}" ] && exit 1\nexec "{shutil.which("keytool")}" "$@"\n')
        shim.chmod(0o755)
        return {**self.environment, 'PATH': f'{shim.parent}{os.pathsep}{os.environ["PATH"]}'}

    def state_of_keys(self):
        return {str(p.relative_to(self.home)): p.read_bytes() for p in self.keystore.parent.rglob('*')}

    def state(self):
        return self.state_of_keys(), self.values.read_bytes(), list(self.repo.glob('local.properties.*'))

    def rotate(self, *answers, environment=None):
        return subprocess.run([sys.executable, str(self.repo / 'tools/signing/rotate_signing_password.py')],
                              input=''.join(answer + '\n' for answer in answers), capture_output=True, text=True,
                              env=environment or self.environment, timeout=120)


class SigningTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.signing = Signing(Path(directory.name))


def fingerprint(signing, password, keystore=None):
    listed = signing.java(password, 'keytool', '-J-Duser.language=en', '-list', '-v', '-keystore',
                          keystore or signing.keystore, '-alias', 'dictation', '-storepass:env', 'PASSWORD')
    return re.search(r'SHA256: ([0-9A-F:]{95})', listed.stdout).group(1)


class RotateTests(SigningTests):
    def test_it_says_the_certificate_fingerprint_is_unchanged_and_names_the_backup(self):
        before = fingerprint(self.signing, OLD)
        result = self.signing.rotate(OLD, NEW, NEW)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(fingerprint(self.signing, NEW), before)
        self.assertIn(f'certificate fingerprint unchanged: SHA-256 {before}', result.stdout)
        backups = [p for p in self.signing.keystore.parent.iterdir() if p != self.signing.keystore]
        self.assertEqual(len(backups), 1, backups)
        self.assertIn(str(backups[0]), result.stdout)
        self.assertTrue(self.signing.signs(OLD, backups[0]))


    def test_afterwards_keystore_and_key_open_with_the_new_password_only(self):
        result = self.signing.rotate(OLD, NEW, NEW)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.signing.opens(NEW))
        self.assertTrue(self.signing.signs(NEW))
        self.assertFalse(self.signing.opens(OLD))
        self.assertFalse(self.signing.signs(OLD))
        self.assertEqual(self.signing.values.read_text(), self.signing.lines(NEW))

    def assert_refused(self, reason, *answers, **options):
        before = self.signing.state()
        result = self.signing.rotate(*answers, **options)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(reason, result.stderr)
        self.assertIn('nothing changed', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(self.signing.state(), before)

    def test_a_wrong_old_password_changes_nothing(self):
        self.assert_refused('old password', 'not-the-password', NEW, NEW)

    def test_two_new_passwords_that_differ_change_nothing(self):
        self.assert_refused('differ', OLD, NEW, NEW + 'x')

    def test_a_failure_while_writing_or_checking_the_new_keystore_changes_nothing(self):
        for step in ('-importkeystore', '-certreq'):
            with self.subTest(step):
                self.assert_refused('keytool failed', OLD, NEW, NEW, environment=self.signing.watched(fail_on=step))

    def test_a_failure_to_write_the_signing_values_changes_nothing(self):
        self.signing.repo.chmod(0o500)
        self.addCleanup(self.signing.repo.chmod, 0o700)
        self.assert_refused('local.properties', OLD, NEW, NEW)

    def test_a_failure_after_the_swap_puts_the_old_keystore_back(self):
        environment = self.signing.watched()
        shim = self.signing.home / 'bin/keytool'
        shim.write_text(shim.read_text().replace('exec ', f'[ "$1" = -certreq ] && rm "{self.signing.values}" '
                                                 f'&& mkdir "{self.signing.values}"\nexec '))
        before = self.signing.state_of_keys()
        result = self.signing.rotate(OLD, NEW, NEW, environment=environment)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('nothing changed', result.stderr)
        self.assertEqual(self.signing.state_of_keys(), before)
        self.assertEqual(list(self.signing.repo.glob('local.properties.*')), [])

    def test_the_signing_values_keep_mode_600_behind_the_link_a_worktree_holds(self):
        main = self.signing.home / 'main.properties'
        self.signing.values.rename(main)
        self.signing.values.symlink_to(main)
        result = self.signing.rotate(OLD, NEW, NEW)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.signing.values.is_symlink())
        self.assertEqual(main.stat().st_mode & 0o777, 0o600)
        self.assertEqual(main.read_text(), self.signing.lines(NEW))

    def test_a_new_password_that_cannot_work_changes_nothing(self):
        for reason, password in (('at least 6', 'five5'), ('same as the old', OLD),
                                 ('printable ASCII', 'back\\slash-71'), ('printable ASCII', ' leading-space'),
                                 ('printable ASCII', 'umlaut-ä-71')):
            with self.subTest(password):
                self.assert_refused(reason, OLD, password, password)

    def test_without_signing_values_it_names_the_command_that_writes_them(self):
        self.signing.values.unlink()
        result = self.signing.rotate(OLD, NEW, NEW)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('tools/signing/set-signing-password.sh', result.stderr)

    def test_no_password_is_in_an_argument_list_or_on_the_terminal(self):
        environment = self.signing.watched()
        script = str(self.signing.repo / 'tools/signing/rotate_signing_password.py')
        pid, terminal = pty.fork()
        if not pid:
            os.execve(sys.executable, [sys.executable, script], environment)
        shown = b''
        answers = [(b'Old password: ', OLD), (b'New password: ', NEW), (b'Repeat new password: ', NEW)]
        while select.select([terminal], [], [], 60)[0]:
            try:
                chunk = os.read(terminal, 4096)
            except OSError:
                break
            if not chunk:
                break
            shown += chunk
            if answers and shown.endswith(answers[0][0]):
                os.write(terminal, answers.pop(0)[1].encode() + b'\n')
        os.close(terminal)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 0, shown)
        arguments = (self.signing.home / 'argv.log').read_text()
        self.assertIn('-importkeystore', arguments)
        for password in (OLD, NEW):
            self.assertNotIn(password.encode(), shown)
            self.assertNotIn(password, arguments)

class SetPasswordTests(SigningTests):
    def test_it_writes_the_signing_values_of_its_checkout_with_mode_600(self):
        self.signing.values.write_text('sdk.dir=/sdk\ndictation.keystorePassword=stale\n')
        self.signing.values.chmod(0o644)
        result = subprocess.run(['bash', str(self.signing.repo / 'tools/signing/set-signing-password.sh')],
                                input=f'{NEW}\n{NEW}\n', capture_output=True, text=True,
                                env=self.signing.environment, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.signing.values.read_text(), self.signing.lines(NEW))
        self.assertEqual(self.signing.values.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(NEW, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
