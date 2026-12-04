"""Create and restore-check a local snapshot while the private deployment is drained."""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def snapshot(database, library, destination):
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    snapshots = sorted(destination.glob('snapshot-*'))
    previous = snapshots[-1] if snapshots else None
    with tempfile.TemporaryDirectory(dir=destination) as tmp:
        stage = Path(tmp) / 'snapshot'
        stage.mkdir()
        with sqlite3.connect(f'file:{database}?mode=ro', uri=True) as source, sqlite3.connect(stage / 'jobs.db') as target:
            source.backup(target)
        entries = {'jobs.db': digest(stage / 'jobs.db')}
        prior = json.loads((previous / 'manifest.json').read_text()) if previous else {}
        for folder, dirs, files in os.walk(library):
            dirs[:] = [d for d in dirs if not d.startswith(('.render-stages', '.skit-', '.save-'))
                       and not (Path(folder) / d).is_symlink()]
            for name in files:
                path = Path(folder) / name
                if path.is_symlink() or not path.is_file() or path.suffix.lower() not in {'.mp4', '.json', '.jpg', '.png'}:
                    continue
                rel = str(Path('library') / path.relative_to(library))
                out = stage / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                checksum = digest(path)
                if previous and prior.get(rel) == checksum:
                    os.link(previous / rel, out)
                else:
                    shutil.copyfile(path, out)
                entries[rel] = checksum
        (stage / 'manifest.json').write_text(json.dumps(entries))
        with tempfile.TemporaryDirectory(dir=tmp) as restore:
            restore_snapshot(stage, Path(restore) / 'verified')
        stage.rename(destination / datetime.now(timezone.utc).strftime('snapshot-%Y%m%dT%H%M%S%f'))
    for old in snapshots[:-1]:
        shutil.rmtree(old)
    print(f'Private backup verified ({len(entries)} library files).')


def restore_snapshot(source, target):
    if target.exists():
        raise FileExistsError('Choose a new restore directory.')
    entries = json.loads((source / 'manifest.json').read_text())
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / 'restored'
        staged.mkdir()
        for name, checksum in entries.items():
            rel = Path(name)
            if rel.is_absolute() or '..' in rel.parts or (rel != Path('jobs.db') and rel.parts[:1] != ('library',)):
                raise ValueError('Invalid backup manifest path')
            out = staged / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / rel, out)
            if digest(out) != checksum:
                raise RuntimeError('Restored file checksum failed')
            if out.suffix == '.json':
                json.loads(out.read_bytes())
        with sqlite3.connect(f'file:{staged / "jobs.db"}?mode=ro', uri=True) as con:
            if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('Database restore check failed')
            con.execute('SELECT count(*) FROM factory_channels').fetchone()
        staged.rename(target)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('--restore', nargs=2, metavar=('SNAPSHOT', 'NEW_DIRECTORY'), type=Path)
    args = parser.parse_args()
    if args.restore:
        restore_snapshot(*args.restore)
    else:
        snapshot(Path('/app/output/jobs.db'), Path('/app/library'), Path('/var/backups/openshorts'))
