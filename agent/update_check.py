"""Read-only check for available OS updates. The agent never installs anything:
only package-manager queries that list upgradable packages are executed, and
the result is cached to keep the periodic load negligible."""
import shutil
import subprocess
import time

TIMEOUT = 60
CACHE_SECONDS = 6 * 3600


def apt_count(completed):
    if completed.returncode != 0:
        return None
    return sum(1 for line in completed.stdout.splitlines() if '[upgradable' in line)


def dnf_count(completed):
    # dnf/yum check-update exits 0 when nothing is upgradable and 100 otherwise.
    if completed.returncode not in (0, 100):
        return None
    if completed.returncode == 0:
        return 0
    lines = [line for line in completed.stdout.splitlines()
             if line.strip() and 'metadata expiration' not in line
             and not line.startswith((' ', '\t', 'Obsoleting', 'Upgrade', 'Last metadata'))]
    return len(lines)


def pacman_count(completed):
    # pacman -Qu / checkupdates print one line per upgradable package.
    if completed.returncode not in (0, 1):
        return None
    return len([line for line in completed.stdout.splitlines() if line.strip()])


MANAGERS = (
    ('apt', ('list', '--upgradable'), apt_count),
    ('dnf', ('check-update',), dnf_count),
    ('yum', ('check-update',), dnf_count),
    ('checkupdates', (), pacman_count),
    ('pacman', ('-Qu',), pacman_count),
)


def manager():
    for name, args, parse in MANAGERS:
        path = shutil.which(name)
        if path:
            return [path, *args], parse
    return None, None


def check_now():
    argv, parse = manager()
    if argv is None:
        return {'status': 'unavailable', 'reason': 'no_package_manager', 'count': None}
    try:
        completed = subprocess.run(argv, capture_output=True, text=True,
                                   timeout=TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {'status': 'unavailable', 'reason': 'check_failed', 'count': None}
    count = parse(completed)
    if count is None or not 0 <= count <= 10**6:
        return {'status': 'unavailable', 'reason': 'check_failed', 'count': None}
    return {'status': 'ok', 'reason': '', 'count': count}


_cache = None  # (monotonic timestamp, result); lost on restart, checked at most once per CACHE_SECONDS


def check():
    global _cache
    now = time.monotonic()
    if _cache is not None and now - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    outcome = check_now()
    _cache = (now, outcome)
    return outcome


def reset_cache():
    global _cache
    _cache = None