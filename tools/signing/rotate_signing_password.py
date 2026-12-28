#!/usr/bin/env python3
import argparse
import getpass
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
DESCRIPTION = ('Change the password of the release keystore and write it into the signing values\n'
               '(local.properties). Run it in a terminal; it asks for the old password once and for the\n'
               'new one twice. The certificate stays the same. The old keystore stays beside the new one,\n'
               'still opening with the old password, until you delete it.')
EXIT_STATUS = 'Exit status: 0 rotated; 1 nothing changed, the output says why; 2 wrong usage.'
PASSWORD_LINE = 'dictation.keystorePassword='
SIGNING_KEYS = ('dictation.keystore', 'dictation.keyAlias', 'dictation.keystorePassword')
SET_VALUES = 'tools/signing/set-signing-password.sh'


def keytool(*arguments, old='', new=''):
    return subprocess.run(['keytool', *arguments], env={**os.environ, 'OLD_PASSWORD': old, 'NEW_PASSWORD': new},
                          stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout


def fingerprint(keystore, alias, password):
    certificate = keytool('-exportcert', '-keystore', str(keystore), '-alias', alias, '-storepass:env',
                          'OLD_PASSWORD', old=password)
    return hashlib.sha256(certificate).hexdigest().upper()


def sign(keystore, alias, password):
    keytool('-certreq', '-keystore', str(keystore), '-alias', alias, '-storepass:env', 'OLD_PASSWORD',
            '-keypass:env', 'OLD_PASSWORD', old=password)


class Refused(Exception):
    pass


def ask(prompt):
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    return sys.stdin.readline().rstrip('\n')


def main():
    argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS,
                            formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    try:
        rotate(ROOT / 'local.properties')
        return 0
    except Refused as error:
        reason = str(error)
    except subprocess.CalledProcessError as error:
        reason = 'keytool failed: ' + (error.output + error.stderr).decode(errors='replace').strip()
    except OSError as error:
        reason = str(error)
    print(f'{reason}\nnothing changed', file=sys.stderr)
    return 1


def unusable(new, old):
    if len(new) < 6:
        return 'the new password needs at least 6 characters'
    if new == old:
        return 'the new password is the same as the old one'
    if not (new.isascii() and new.isprintable()) or '\\' in new or new.startswith(' '):
        return 'the new password must be printable ASCII without backslash or leading space, or the build misreads it'
    return None


def swap(keystore, rotated, values, content):
    handle, staged = tempfile.mkstemp(dir=values.parent, prefix=values.name + '.')
    try:
        with os.fdopen(handle, 'w') as stream:
            os.fchmod(handle, 0o600)
            stream.write(content)
        backup = keystore.with_name(f'{keystore.name}.before-rotation-{time.strftime("%Y%m%d-%H%M%S")}')
        os.link(keystore, backup)
        try:
            os.replace(rotated, keystore)
            os.replace(staged, values)
        except BaseException:
            os.replace(backup, keystore)
            raise
    finally:
        Path(staged).unlink(missing_ok=True)
    return backup


def rotate(values):
    lines = values.read_text().splitlines(keepends=True) if values.is_file() else []
    signing = dict(line.rstrip('\n').split('=', 1) for line in lines if line.startswith('dictation.') and '=' in line)
    if not all(signing.get(key) for key in SIGNING_KEYS):
        raise Refused(f'{values} lacks the signing values; write them first with {SET_VALUES}')
    keystore = Path(signing['dictation.keystore']).resolve()
    alias = signing['dictation.keyAlias']
    if not keystore.is_file():
        raise Refused(f'keystore not found at {keystore}')
    old = ask('Old password: ')
    try:
        before = fingerprint(keystore, alias, old)
    except subprocess.CalledProcessError:
        raise Refused(f'cannot open {keystore} with that old password')
    new = ask('New password: ')
    if ask('Repeat new password: ') != new:
        raise Refused('the two new passwords differ')
    if problem := unusable(new, old):
        raise Refused(problem)
    with tempfile.TemporaryDirectory(dir=keystore.parent) as scratch:
        rotated = Path(scratch) / keystore.name
        keytool('-importkeystore', '-noprompt', '-srckeystore', str(keystore), '-srcstorepass:env', 'OLD_PASSWORD',
                '-destkeystore', str(rotated), '-deststoretype', 'PKCS12', '-deststorepass:env', 'NEW_PASSWORD',
                old=old, new=new)
        after = fingerprint(rotated, alias, new)
        if after != before:
            raise Refused('the certificate fingerprint changed')
        sign(rotated, alias, new)
        os.chmod(rotated, keystore.stat().st_mode)
        backup = swap(keystore, rotated, values.resolve(),
                      ''.join(PASSWORD_LINE + new + '\n' if line.startswith(PASSWORD_LINE) else line for line in lines))
    print(f'certificate fingerprint unchanged: SHA-256 {":".join(re.findall("..", after))}')
    print(f'old keystore, old password: {backup}; delete it once a build works')
    print(f'new password written: {values}')


if __name__ == '__main__':
    raise SystemExit(main())
