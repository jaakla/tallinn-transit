"""Acquire the BBBike OSM extract and repin its provenance; pipeline.py builds it.

The download must match the checksum that BBBike publishes, be readable and not be
clearly smaller than the pinned extract before any project file is changed.
When upstream still serves the pinned extract, nothing is written at all.
GTFS feeds, GPS fixtures and maps are outside this update.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.request

import osmium
import yaml

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://download.bbbike.org/osm/bbbike/Tallinn/Tallinn.osm.pbf'
CHECKSUMS = 'https://download.bbbike.org/osm/bbbike/Tallinn/CHECKSUM.txt'
PBF = 'data/source/tallinn-walk.osm.pbf'
RECEIPT = 'data/source/walk-acquisition.json'
RECEIPT_HEADERS = ['Content-Type', 'ETag', 'Last-Modified', 'Content-Length']
MAX_DOWNLOAD = 64 * 1024 * 1024
ATTEMPTS, RETRY_SECONDS = 3, 30
# From 24.10 to 19.12.2026 every count grew, by 0.3 % (relations) to 1.8 % (highways).
MISSING_PERCENT = 2  # An extract that lacks this much or more of any kind is refused.


def fetch(url):
    request = urllib.request.Request(url, headers={
        'User-Agent': 'Tallinn-liigub walking network updater', 'Accept-Encoding': 'identity',
    })
    with urllib.request.urlopen(request, timeout=60) as response:
        if response.status != 200:
            raise ValueError(f'OSM download returned HTTP {response.status}')
        body = response.read(MAX_DOWNLOAD + 1)
        if len(body) > MAX_DOWNLOAD:
            raise ValueError('OSM download exceeds size limit')
        # A bounded read() returns a short body without an error when the connection drops.
        if response.headers.get('Content-Length') != str(len(body)):
            raise ValueError(f'Incomplete OSM download: {len(body)} of {response.headers.get("Content-Length")} bytes')
        return body, {key.lower(): value for key, value in response.headers.items()}


def published_md5(text):
    """Read the extract's entry; BBBike separates sum and name by one or two spaces."""
    sums = re.findall(r'^([0-9a-f]{32}) +Tallinn\.osm\.pbf$', text, re.MULTILINE)
    if len(sums) != 1:
        raise ValueError('BBBike CHECKSUM.txt has no single entry for Tallinn.osm.pbf')
    return sums[0]


def count_objects(path):
    """Read the whole file; one cut between two blocks is still readable, but has fewer objects."""
    counts = dict.fromkeys(['nodes', 'ways', 'highways', 'relations'], 0)

    class Counter(osmium.SimpleHandler):
        def node(self, _):
            counts['nodes'] += 1

        def way(self, way):
            counts['ways'] += 1
            counts['highways'] += 'highway' in way.tags

        def relation(self, _):
            counts['relations'] += 1
    try:
        Counter().apply_file(str(path))
    except RuntimeError as error:
        raise ValueError(f'OSM extract is not a readable PBF: {error}') from error
    return counts


def check_complete(old, new):
    """Relations come last in a PBF, so a file cut at the end loses them first."""
    for kind, count in new.items():
        if not count or count * 100 <= old[kind] * (100 - MISSING_PERCENT):
            raise ValueError(f'Incomplete OSM extract: {count} {kind}; the pinned one has {old[kind]}')


def acquire(pinned, fetcher, sleep):
    """Return a verified extract as (body, headers), or None when it is the pinned one."""
    for attempt in range(ATTEMPTS):
        if attempt:
            sleep(RETRY_SECONDS)
        body, headers = fetcher(URL)
        if hashlib.sha256(body).hexdigest() == pinned:
            return None
        checksums, _ = fetcher(CHECKSUMS)
        # MD5 finds a damaged or incomplete file; HTTPS vouches for the source.
        if hashlib.md5(body, usedforsecurity=False).hexdigest() == published_md5(checksums.decode()):
            return body, headers
        print('The extract does not match CHECKSUM.txt; BBBike may be publishing a new one.')
    raise ValueError(f'OSM extract does not match the published checksum after {ATTEMPTS} attempts')


def update(root=ROOT, fetcher=fetch, now=lambda: dt.datetime.now(dt.timezone.utc), sleep=time.sleep):
    """Return the new SHA-256, or None when upstream still serves the pinned extract."""
    project_path = root / 'project.yaml'
    project = yaml.safe_load(project_path.read_text())
    source = project['sources']['walk_osm']
    if source['pin']['path'] != PBF or source['source_url'] != URL:
        raise ValueError('walk_osm: unexpected source path or URL')
    acquired = acquire(source['pin']['sha256'].removeprefix('sha256:'), fetcher, sleep)
    if acquired is None:
        print('Upstream still serves the pinned extract; nothing to update.')
        return None
    body, headers = acquired
    retrieved = now().astimezone(dt.timezone.utc).isoformat()
    sha = hashlib.sha256(body).hexdigest()
    with tempfile.TemporaryDirectory(dir=root, prefix='.walk-download-') as directory:
        download = Path(directory) / 'tallinn-walk.osm.pbf'
        download.write_bytes(body)
        # BBBike could publish a partial extract with a correct checksum, and the transfer
        # comparison sees only walks near stops.
        check_complete(count_objects(root / PBF), count_objects(download))
        source['access'].update(method='https', retrieved_at=retrieved)
        source['access']['file'].update(size_bytes=len(body))
        source['pin'].update(sha256='sha256:' + sha, captured_at=retrieved)
        source['version'] = {'identifier': sha}
        if 'last-modified' in headers:
            source['version']['published_at'] = headers['last-modified']
        receipt = {'url': URL, 'retrieved_at': retrieved,
                   'headers': {k: headers[k.lower()] for k in RECEIPT_HEADERS if k.lower() in headers}, 'sha256': sha}
        receipt_text = json.dumps(receipt, ensure_ascii=False, indent=2) + '\n'
        project_text = yaml.safe_dump(project, sort_keys=False, allow_unicode=True, width=100)
        os.replace(download, root / PBF)
    (root / RECEIPT).write_text(receipt_text)
    project_path.write_text(project_text)
    print(f'Acquired and repinned the OSM extract {sha}. Run pipeline.py and compare transfers before publishing.')
    return sha


def main(argv=None, fetcher=fetch):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT, help='Project directory (also useful for isolated validation)')
    sha = update(parser.parse_args(argv).root, fetcher)
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as stream:
            stream.write(f'changed={"true" if sha else "false"}\nsha256={sha or ""}\n')


if __name__ == '__main__':
    main()
