"""Acquire the BBBike OSM extract and repin its provenance; pipeline.py builds it.

The download must match the checksum that BBBike publishes, be readable and keep
the size of the pinned road network before any project file is changed.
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
MIN_HIGHWAYS_KEPT = 0.9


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


def count_highways(path):
    """Decompress every block and count roads; a file cut between two blocks is still readable."""
    class Highways(osmium.SimpleHandler):
        count = 0

        def way(self, way):
            self.count += 'highway' in way.tags
    handler = Highways()
    try:
        handler.apply_file(str(path))
    except RuntimeError as error:
        raise ValueError(f'OSM extract is not a readable PBF: {error}') from error
    if not handler.count:
        raise ValueError('OSM extract contains no highways')
    return handler.count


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
        # The transfer comparison sees only walks near stops. This also covers roads elsewhere,
        # should BBBike itself publish a partial extract with a correct checksum.
        old, new = count_highways(root / PBF), count_highways(download)
        if new < old * MIN_HIGHWAYS_KEPT:
            raise ValueError(f'OSM extract has {new} highways; the pinned one has {old}')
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
