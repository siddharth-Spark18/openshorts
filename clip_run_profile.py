"""Resource observations for a local clipping attempt, sampled by its supervisor."""
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import jobs_db


class ClipRunProfile:
    def __init__(self, job_id):
        self.job_id = job_id
        self.started = datetime.now(timezone.utc).isoformat()
        self.stage = 'prepare'
        self.changed = time.monotonic()
        self.seconds = Counter()
        self.peak = None

    def observe_line(self, line):
        markers = [('Downloading video from YouTube', 'download'), ('Transcribing video', 'transcription'),
                   ('Analyzing with ', 'selection'), ('Processing clip:', 'render')]
        for marker, stage in markers:
            if marker in line and self.stage != stage:
                now = time.monotonic()
                self.seconds[self.stage] += now - self.changed
                self.changed = now
                self.stage = stage
                break

    def sample(self, pid):
        if not os.path.isdir('/proc/self/task'):
            return
        pending, seen, total = [pid], set(), 0
        while pending:
            child = pending.pop()
            if child in seen:
                continue
            seen.add(child)
            try:
                proc = Path('/proc') / str(child)
                total += int((proc / 'statm').read_text().split()[1]) * os.sysconf('SC_PAGE_SIZE') // 1024
                for task in (proc / 'task').iterdir():
                    pending.extend(map(int, (task / 'children').read_text().split()))
            except (OSError, ValueError, IndexError):
                continue
        if total:
            self.peak = max(self.peak or 0, total)

    def finish(self, code):
        self.seconds[self.stage] += time.monotonic() - self.changed
        try:
            with jobs_db._conn() as con:
                con.execute('INSERT OR REPLACE INTO clip_run_profiles VALUES (?,?,?,?,?,?)',
                            (self.job_id, self.started, self.stage, json.dumps(dict(self.seconds)), self.peak, code))
        except Exception as exc:
            print(f'Could not save clipping resource measurements: {type(exc).__name__}')
