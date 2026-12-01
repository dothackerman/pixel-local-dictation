import re


def code(source):
    blank = lambda match: re.sub(r'[^\n]', ' ', match.group(0))
    return re.sub(r'(?<![:"\w])//[^\n]*', '', re.sub(r'/\*.*?\*/', blank, source, flags=re.S))
