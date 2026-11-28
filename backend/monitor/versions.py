import re

# SemVer 2.0.0: numeric core, optional prerelease and build identifiers.
_NUMBER = r'(?:0|[1-9][0-9]*)'
_PRE = r'(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)'
_BUILD = r'[0-9A-Za-z-]+'
_SEMVER = re.compile(
    rf'{_NUMBER}\.{_NUMBER}\.{_NUMBER}'
    rf'(?:-{_PRE}(?:\.{_PRE})*)?'
    rf'(?:\+{_BUILD}(?:\.{_BUILD})*)?'
)


def valid_agent_version(value):
    return isinstance(value, str) and len(value) <= 64 and _SEMVER.fullmatch(value) is not None
