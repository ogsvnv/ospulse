#!/usr/bin/env bash
# Repair installed updater helpers through the agent's existing root installer.
set -uo pipefail

usage() {
    echo "Usage: $0 [--dry-run] [--interactive] SSH_HOST [SSH_HOST ...]" >&2
}

dry_run=false
interactive=false
hosts=()
for arg in "$@"; do
    case "$arg" in
        --dry-run) dry_run=true ;;
        --interactive) interactive=true ;;
        --*) usage; exit 2 ;;
        *) hosts+=("$arg") ;;
    esac
done

if ((${#hosts[@]} == 0)); then
    usage
    exit 2
fi

failed=0
for host in "${hosts[@]}"; do
    printf '\n==> %s: %s\n' "$host" 'repair agent updater'
    if $dry_run; then
        printf 'DRY RUN: ssh %q sudo /usr/local/bin/ospulse-agent --update\n' "$host"
        continue
    fi

    ssh_args=(-o ConnectTimeout=10)
    $interactive && ssh_args+=(-tt)
    if ssh "${ssh_args[@]}" -- "$host" sudo /usr/local/bin/ospulse-agent --update; then
        printf 'OK: %s\n' "$host"
    else
        status=$?
        printf 'FAILED: %s (ssh/installer exit %s)\n' "$host" "$status" >&2
        failed=$((failed + 1))
    fi
done

printf '\nUpdater repair: %s succeeded, %s failed.\n' \
    "$((${#hosts[@]} - failed))" "$failed"
((failed == 0))
