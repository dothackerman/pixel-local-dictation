#!/usr/bin/env python3
import argparse
import getpass
import hashlib
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
DESCRIPTION = ('Change the password of the release keystore and write it into the signing values\n'
               '(local.properties). Run it in a terminal; it asks for the old password once and for the\n'
               'new one twice. The certificate stays the same. The old keystore stays beside the new one,\n'
               'still opening with the old password, until you delete it.\n\n'
               'If it is killed while swapping the two files in (SIGTERM, power loss), the keystore may have the\n'
               'new password and local.properties still the old one. If a build then fails: the backup file\n'
               'release.jks.before-rotation-<time> beside the keystore opens with the old password; move it\n'
               'back over the keystore. A local.properties.* file left behind holds the new password; delete it.\n\n'
               'It refuses a new password the build would misread, by the same rule as set-signing-password.sh:\n'
               'printable ASCII, no backslash, no leading space.')
EXIT_STATUS = ('Exit status: 0 rotated; 1 nothing changed, the output says why; 2 wrong usage;\n'
               '3 something did change, the output says what and names the old keystore.')
PASSWORD_KEY = 'dictation.keystorePassword'
SIGNING_KEYS = ('dictation.keystore', 'dictation.keyAlias', PASSWORD_KEY)
SIGNING_LINE = re.compile(r'[ \t\f]*(?P<key>dictation\.(?:keystorePassword|keystore|keyAlias))'
                          r'(?P<separator>[ \t\f]*[=:][ \t\f]*|[ \t\f]+)(?P<value>[^\r\n]*)')
SET_VALUES = 'tools/signing/set-signing-password.sh'


def keytool(*arguments, old='', new=''):
    return subprocess.run(['keytool', *arguments], env={**os.environ, 'OLD_PASSWORD': old, 'NEW_PASSWORD': new},
                          stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout


def complaint(error):
    return (error.output + error.stderr).decode(errors='replace').strip()


def fingerprint(keystore, alias, password):
    certificate = keytool('-exportcert', '-keystore', str(keystore), '-alias', alias, '-storepass:env',
                          'OLD_PASSWORD', old=password)
    return hashlib.sha256(certificate).hexdigest().upper()


def check_key_opens(keystore, alias, password):
    keytool('-certreq', '-keystore', str(keystore), '-alias', alias, '-storepass:env', 'OLD_PASSWORD',
            '-keypass:env', 'OLD_PASSWORD', old=password)


class Refused(Exception):
    pass


class PartlyChanged(Exception):
    pass


def ask(prompt):
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    return sys.stdin.readline().rstrip('\n')


def main():
    argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS,
                            formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    values_file = ROOT / 'local.properties'
    try:
        certificate, backup = rotate(values_file)
        return report(certificate, backup, values_file)
    except PartlyChanged as error:
        print(error, file=sys.stderr)
        return 3
    except Refused as error:
        reason = str(error)
    except subprocess.CalledProcessError as error:
        reason = f'keytool failed: {complaint(error)}'
    except OSError as error:
        reason = str(error)
    except (KeyboardInterrupt, EOFError):
        reason = '\ncancelled'
    print(f'{reason}\nnothing changed', file=sys.stderr)
    return 1


def report(certificate, backup, values_file):
    try:
        print(f'certificate fingerprint unchanged: SHA-256 {":".join(re.findall("..", certificate))}')
        print(f'old keystore, old password: {backup}; delete it once a build works')
        print(f'new password written: {values_file}', flush=True)
        return 0
    except OSError as error:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        raise PartlyChanged(f'rotated, but the report failed: {error}\nthe keystore and {values_file} have the new '
                            f'password; the old keystore, with the old password, is {backup}')


def unusable(new, old):
    if len(new) < 6:
        return 'the new password needs at least 6 characters'
    if new == old:
        return 'the new password is the same as the old one'
    if not (new.isascii() and new.isprintable()) or '\\' in new or new.startswith(' '):
        return 'the new password must be printable ASCII without backslash or leading space, or the build misreads it'
    return None


def with_password(line, password):
    found = SIGNING_LINE.match(line)
    if not found or found['key'] != PASSWORD_KEY:
        return line
    separator = found['separator']
    if not separator.strip() and password.startswith(('=', ':')):
        separator += '='
    return line[:found.start('separator')] + separator + password + line[found.end('value'):]


def undo_swap(keystore, backup, values_file, failure):
    try:
        if keystore.samefile(backup):
            backup.unlink()
        else:
            os.replace(backup, keystore)
    except OSError as error:
        raise PartlyChanged(f'{failure}; undoing that failed too: {error}\n{values_file} still has the old password. '
                            f'Compare {keystore} with {backup}, the old keystore, which opens with the old password.')


def swap(keystore, rotated, values_file, content):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    handle, staged = tempfile.mkstemp(dir=values_file.parent, prefix=values_file.name + '.')
    try:
        with os.fdopen(handle, 'w') as stream:
            os.fchmod(handle, 0o600)
            stream.write(content)
        backup = keystore.with_name(f'{keystore.name}.before-rotation-{time.strftime("%Y%m%d-%H%M%S")}')
        os.link(keystore, backup)
        try:
            os.replace(rotated, keystore)
            os.replace(staged, values_file)
        except BaseException as failure:
            undo_swap(keystore, backup, values_file, failure)
            raise
    finally:
        Path(staged).unlink(missing_ok=True)
    return backup


def rotate(values_file):
    lines = values_file.read_text().splitlines(keepends=True) if values_file.is_file() else []
    signing = {found['key']: found['value'] for found in map(SIGNING_LINE.match, lines) if found}
    if not all(signing.get(key, '').strip() for key in SIGNING_KEYS):
        raise Refused(f'{values_file} lacks the signing values; write them first with {SET_VALUES}')
    keystore = (values_file.parent / 'app' / signing['dictation.keystore']).resolve()
    alias = signing['dictation.keyAlias']
    if not keystore.is_file():
        raise Refused(f'keystore not found at {keystore}')
    old = ask('Old password: ')
    try:
        before = fingerprint(keystore, alias, old)
    except subprocess.CalledProcessError as error:
        raise Refused(f'cannot read alias {alias} of {keystore} with that old password; keytool says:\n'
                      f'{complaint(error)}')
    new = ask('New password: ')
    if ask('Repeat new password: ') != new:
        raise Refused('the two new passwords differ')
    if problem := unusable(new, old):
        raise Refused(problem)
    with tempfile.TemporaryDirectory(dir=keystore.parent, ignore_cleanup_errors=True) as scratch:
        rotated = Path(scratch) / keystore.name
        keytool('-importkeystore', '-noprompt', '-srckeystore', str(keystore), '-srcstorepass:env', 'OLD_PASSWORD',
                '-destkeystore', str(rotated), '-deststoretype', 'PKCS12', '-deststorepass:env', 'NEW_PASSWORD',
                old=old, new=new)
        after = fingerprint(rotated, alias, new)
        if after != before:
            raise Refused('the certificate fingerprint changed')
        check_key_opens(rotated, alias, new)
        os.chmod(rotated, keystore.stat().st_mode)
        backup = swap(keystore, rotated, values_file.resolve(),
                      ''.join(with_password(line, new) for line in lines))
    return after, backup


if __name__ == '__main__':
    raise SystemExit(main())
