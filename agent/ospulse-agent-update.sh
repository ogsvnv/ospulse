#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin
repo=https://github.com/ogsvnv/ospulse.git
app=/opt/ospulse-agent
target_file=/run/ospulse-agent-update/target-version
[[ -f /etc/ospulse/agent.json && -x "$app/venv/bin/python" && -r "$target_file" ]] || exit 1
exec 9>/run/lock/ospulse-agent.lock
flock -w 600 9 || exit 1
trap 'rm -f -- "$target_file"' EXIT
version=$(python3 - "$target_file" <<'PYREQUEST'
import os
import stat
import sys

fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
with os.fdopen(fd, 'r', encoding='ascii') as stream:
    if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
        raise SystemExit('Update request must be a regular file')
    value = stream.read(65)
if len(value) > 64:
    raise SystemExit('Update request is too large')
print(value.strip())
PYREQUEST
)
rm -f -- "$target_file"
pattern='^[0-9]{2}\.(0[1-9]|1[0-2])\.(0[1-9]|[12][0-9]|3[01])\.[1-9][0-9]*$'
[[ "$version" =~ $pattern ]] || { echo 'Invalid requested version' >&2; exit 2; }
python3 - "$version" "$(tr -d '\r\n' < /etc/ospulse/version)" <<'PYVERSION'
from datetime import datetime
import sys

def parts(value):
    datetime.strptime('20' + '.'.join(value.split('.')[:3]), '%Y.%m.%d')
    return tuple(int(part) for part in value.split('.'))

requested, installed = map(parts, sys.argv[1:])
if requested < installed:
    raise SystemExit('Refusing to downgrade the agent')
PYVERSION
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
# Use main only when its declared version matches; otherwise use the exact
# immutable release tag. The tag is authoritative because VERSION may describe
# the server release cadence rather than the agent release cadence.
source_ref=main
if ! git clone --quiet --depth 1 --branch main "$repo" "$tmp/src" 2>/dev/null ||
   [[ "$(tr -d '\r\n' < "$tmp/src/VERSION")" != "$version" ]]; then
    rm -rf -- "$tmp/src"
    git clone --quiet --depth 1 --branch "v$version" "$repo" "$tmp/src"
    source_ref="v$version"
fi
if [[ "$source_ref" == "v$version" ]]; then
    tag_commit=$(git -C "$tmp/src" rev-parse --verify "refs/tags/$source_ref^{commit}" 2>/dev/null || true)
    head_commit=$(git -C "$tmp/src" rev-parse --verify 'HEAD^{commit}')
    if [[ -z "$tag_commit" || "$tag_commit" != "$head_commit" ]]; then
        echo 'Requested release tag does not match the checked-out source' >&2
        exit 2
    fi
fi
bash "$tmp/src/agent/apply-update.sh" update "$version"
rm -f -- "$target_file"
