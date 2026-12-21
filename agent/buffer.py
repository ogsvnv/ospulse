"""Bounded on-disk buffer for measurements missed while the server is unreachable.

The buffer is append-only JSONL; each line is one buffered sample. It is capped by
byte size, entry count and age so a long outage can never exhaust the disk: once a
cap is exceeded the oldest entries are dropped first. The agent owns the file and
degrades gracefully — if the directory is not writable, buffering is simply disabled
and the agent keeps running exactly as before (old agents are unaffected).

Flush semantics: ``plan()`` returns the buffered entries in order (oldest first)
without removing them; the caller posts each one and then calls ``commit(n)`` to
discard the first ``n`` entries. A crash mid-flush therefore re-sends at most the
uncommitted tail, which the backend deduplicates by ``buffer_id``.
"""
import json
import os
import tempfile
import time
import uuid

MAX_ENTRIES = 5000
MAX_BYTES = 2 * 1024 * 1024
MAX_AGE = 6 * 3600
BUFFER_FILE = 'buffer.jsonl'
OFFSET_FILE = 'buffer.offset'


class MetricBuffer:
    def __init__(self, directory, max_entries=MAX_ENTRIES, max_bytes=MAX_BYTES,
                 max_age=MAX_AGE, now=None):
        self.directory = str(directory)
        self.path = os.path.join(self.directory, BUFFER_FILE)
        self.offset_path = os.path.join(self.directory, OFFSET_FILE)
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.max_age = max_age
        self.now = now or time.time
        self.dropped = 0
        self.entries = 0
        self.bytes = 0
        self.offset = 0
        self.enabled = True
        self._load()

    # -- persistence ---------------------------------------------------------
    def _load(self):
        try:
            os.makedirs(self.directory, exist_ok=True)
        except OSError:
            self.enabled = False
            return
        if not os.access(self.directory, os.W_OK):
            self.enabled = False
            return
        try:
            with open(self.path, 'r', encoding='utf-8') as stream:
                lines = stream.read().splitlines()
        except FileNotFoundError:
            lines = []
        except OSError:
            lines = []
        self.entries = len(lines)
        self.bytes = sum(len(line.encode('utf-8')) + 1 for line in lines)
        try:
            with open(self.offset_path, 'r', encoding='ascii') as stream:
                self.offset = max(0, int(stream.read().strip() or 0))
        except (FileNotFoundError, ValueError, OSError):
            self.offset = 0
        self.offset = min(self.offset, self.entries)

    def _write_offset(self):
        if not self.enabled:
            return
        try:
            fd, tmp = tempfile.mkstemp(dir=self.directory, prefix='.offset-')
            with os.fdopen(fd, 'w', encoding='ascii') as stream:
                stream.write(str(self.offset))
            os.replace(tmp, self.offset_path)
        except OSError:
            self.enabled = False

    def _rewrite(self, lines):
        """Atomically replace the buffer with ``lines`` (list of raw JSON lines)."""
        if not self.enabled:
            return
        try:
            fd, tmp = tempfile.mkstemp(dir=self.directory, prefix='.buffer-')
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                for line in lines:
                    stream.write(line + '\n')
            os.replace(tmp, self.path)
        except OSError:
            self.enabled = False
            return
        self.entries = len(lines)
        self.bytes = sum(len(line.encode('utf-8')) + 1 for line in lines)

    # -- buffering -----------------------------------------------------------
    def append(self, metrics, sampled_at=None):
        """Buffer one measurement (flat ``{buffer_id, sampled_at, <metrics>}``).

        Returns True if stored, False if buffering is disabled.
        """
        if not self.enabled:
            return False
        sampled_at = int(sampled_at if sampled_at is not None else self.now())
        entry = dict(metrics)
        entry['buffer_id'] = uuid.uuid4().hex
        entry['sampled_at'] = sampled_at
        line = json.dumps(entry, ensure_ascii=False, separators=(',', ':'))
        try:
            with open(self.path, 'a', encoding='utf-8') as stream:
                stream.write(line + '\n')
        except OSError:
            self.enabled = False
            return False
        self.entries += 1
        self.bytes += len(line.encode('utf-8')) + 1
        if self.entries > self.max_entries or self.bytes > self.max_bytes:
            self._compact()
        return True

    def _compact(self):
        """Drop oldest entries until the buffer fits its caps; count real losses."""
        try:
            with open(self.path, 'r', encoding='utf-8') as stream:
                lines = stream.read().splitlines()
        except OSError:
            return
        cutoff = self.now() - self.max_age
        keep = []
        size = 0
        for line in reversed(lines):  # newest first
            try:
                sampled_at = json.loads(line).get('sampled_at', 0)
            except ValueError:
                sampled_at = 0
            line_bytes = len(line.encode('utf-8')) + 1
            if len(keep) >= self.max_entries or size + line_bytes > self.max_bytes or sampled_at < cutoff:
                break
            keep.append(line)
            size += line_bytes
        keep.reverse()
        removed = len(lines) - len(keep)
        if removed:
            # Entries below the offset were already acknowledged; only the rest is a loss.
            self.dropped += max(0, removed - self.offset)
            self.offset = max(0, self.offset - removed)
        self._rewrite(keep)
        self._write_offset()

    # -- flushing --------------------------------------------------------------
    def plan(self):
        """Return acknowledged-pending entries in order without removing them."""
        if not self.enabled:
            return []
        try:
            with open(self.path, 'r', encoding='utf-8') as stream:
                lines = stream.read().splitlines()
        except OSError:
            return []
        entries = []
        for line in lines[self.offset:]:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
        return entries

    def commit(self, count):
        """Discard the first ``count`` acknowledged entries and persist the offset."""
        if not self.enabled or count <= 0:
            return
        self.offset = min(self.entries, self.offset + count)
        self._write_offset()

    def clear(self):
        """Remove the buffer entirely (used after a fully successful flush)."""
        self.offset = 0
        self.entries = 0
        self.bytes = 0
        if not self.enabled:
            return
        for path in (self.path, self.offset_path):
            try:
                os.unlink(path)
            except OSError:
                pass

    @property
    def pending(self):
        return max(0, self.entries - self.offset)