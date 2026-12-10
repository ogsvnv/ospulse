import re
from datetime import date

# Keep SemVer support for agents that have not yet received a CalVer update.
_NUMBER = r'(?:0|[1-9][0-9]*)'
_PRE = r'(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)'
_BUILD = r'[0-9A-Za-z-]+'
_SEMVER = re.compile(
    rf'{_NUMBER}\.{_NUMBER}\.{_NUMBER}'
    rf'(?:-{_PRE}(?:\.{_PRE})*)?'
    rf'(?:\+{_BUILD}(?:\.{_BUILD})*)?'
)
_CALVER = re.compile(
    r'(?P<year>[0-9]{2})\.'
    r'(?P<month>0[1-9]|1[0-2])\.'
    r'(?P<day>0[1-9]|[12][0-9]|3[01])\.'
    r'(?P<sequence>[1-9][0-9]*)'
)


def valid_agent_version(value):
    if not isinstance(value, str) or len(value) > 64:
        return False
    match = _CALVER.fullmatch(value)
    if match:
        try:
            date(2000 + int(match.group('year')),
                 int(match.group('month')), int(match.group('day')))
        except ValueError:
            return False
        return True
    return _SEMVER.fullmatch(value) is not None
