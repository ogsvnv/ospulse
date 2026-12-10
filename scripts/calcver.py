#!/usr/bin/env python3
"""Calculate the next daily CalVer from deployed and reserved Git tags."""

import argparse
from datetime import datetime
import re
import sys

_DATE_RE = re.compile(r"\\d{2}\\.\\d{2}\\.\\d{2}\\Z")
_VERSION_RE = re.compile(
    r"(?P<date>\\d{2}\\.(?:0[1-9]|1[0-2])\\."
    r"(?:0[1-9]|[12][0-9]|3[01]))\\."
    r"(?P<sequence>[1-9][0-9]*)\\Z"
)
_TAG_PREFIXES = ("refs/tags/v", "refs/tags/deploy-reservation-")


def valid_date(value):
    """Return whether YY.MM.DD is a real calendar date."""
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(f"20{value}", "%Y.%m.%d")
    except ValueError:
        return False
    return True


def next_version(date_value, refs):
    """Return the first unused sequence for date_value."""
    if not valid_date(date_value):
        raise ValueError(f"Invalid CalVer date: {date_value}")

    highest = 0
    for ref in refs:
        for prefix in _TAG_PREFIXES:
            if not ref.startswith(prefix):
                continue
            match = _VERSION_RE.fullmatch(ref[len(prefix):])
            if match and match.group("date") == date_value:
                highest = max(highest, int(match.group("sequence")))
            break
    return f"{date_value}.{highest + 1}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date",
        default=datetime.now().strftime("%y.%m.%d"),
        help="local deployment date in YY.MM.DD format",
    )
    args = parser.parse_args()
    try:
        print(next_version(args.date, (line.strip() for line in sys.stdin)))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
