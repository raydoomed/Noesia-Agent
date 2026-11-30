import re

PREFIX = '::preview{'
_DIRECTIVE = re.compile(r'::preview\{file="(?P<path>[^"]*)"\}')


def might_be_preview(data: str) -> bool:
    """这段还没写完的半行，将来会不会变成 `::preview{…}` 行？"""
    s = (data or '').lstrip()
    if not s:
        return False
    if PREFIX.startswith(s):
        return True
    return PREFIX in s


def split_line(line: str):
    """一行拆成（指令前面要照常显示的文字, 引号里的路径或 None）。

    未闭合/空路径都按普通文字处理。
    """
    body = (line or '').rstrip('\r')
    match = _DIRECTIVE.search(body)
    if match is None:
        return body, None
    path = match.group('path').replace('\\\\', '\\').strip()
    if not path:
        return body, None
    return body[:match.start()].strip(), path
