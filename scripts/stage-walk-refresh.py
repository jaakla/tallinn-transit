"""Stage exactly the files that a walking network refresh writes; fail on any other change.

The list comes from project.yaml: its declared outputs, their copies in public/data,
the repinned source and the run record of the build that just finished.
"""
from pathlib import Path
import re
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = 'data/source/walk-acquisition.json'


def expected_files(project):
    """Return (tracked files that may change, new run record)."""
    outputs = {output['path'] for output in project['outputs'].values() if not output['path'].startswith('dist/')}
    copies = {'public/data/' + Path(path).name for path in outputs if path.startswith('data/derived/')}
    latest = project['runs']['latest']
    return outputs | copies | {
        project['sources']['walk_osm']['pin']['path'], RECEIPT, latest['validation_report']['path'],
        'project.yaml', 'index.html', 'public/data/project.json'}, latest['record']['path']


def stage(root=ROOT):
    def git(*args):
        return subprocess.run(['git', *args], cwd=root, check=True, capture_output=True, text=True).stdout
    project = yaml.safe_load((root / 'project.yaml').read_text())
    tracked, record = expected_files(project)
    if not re.fullmatch(r'runs/run-\d{8}-\d{6}\.json', record):
        raise ValueError(f'Unexpected run record path: {record}')
    status = git('status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames')
    changes = {entry[3:]: entry[:2] for entry in status.split('\0') if entry}
    unexpected = [f'{state} {path}' for path, state in sorted(changes.items())
                  if state != ('??' if path == record else ' M') or path not in tracked | {record}]
    if unexpected:
        raise ValueError('The refresh changed unexpected files:\n' + '\n'.join(unexpected))
    missing = {project['sources']['walk_osm']['pin']['path'], RECEIPT, 'project.yaml', record} - changes.keys()
    if missing:
        raise ValueError('The refresh did not change: ' + ', '.join(sorted(missing)))
    git('add', '--', *sorted(changes))
    return sorted(changes)


if __name__ == '__main__':
    print('\n'.join(stage()))
