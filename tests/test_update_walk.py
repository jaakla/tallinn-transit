"""A failed or unchanged OSM download must leave the pinned extract and its provenance alone."""
import contextlib
import datetime as dt
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

import osmium
import yaml

SPEC = importlib.util.spec_from_file_location('update_walk', Path(__file__).resolve().parents[1] / 'scripts/update-walk.py')
updater = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(updater)
NOW = dt.datetime(2027, 1, 15, 6, tzinfo=dt.timezone.utc)
HEADERS = {'etag': '"new"', 'last-modified': 'Sat, 09 Jan 2027 16:00:00 GMT', 'content-type': 'application/x-pbf',
           'content-length': '123', 'set-cookie': 'must not be stored'}


def extract(tags, ways=1, relations=1, nodes=3):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'extract.osm.pbf'
        writer = osmium.SimpleWriter(str(path))
        for i in range(1, nodes + 1):
            writer.add_node(osmium.osm.mutable.Node(id=i, location=(24.7 + i / 10000, 59.4)))
        for i in range(1, ways + 1):
            writer.add_way(osmium.osm.mutable.Way(id=i, nodes=[1, 2, 3], tags=tags))
        for i in range(1, relations + 1):
            writer.add_relation(osmium.osm.mutable.Relation(id=i, members=[('w', 1, '')], tags={'type': 'route'}))
        writer.close()
        return path.read_bytes()


def without_last_block(body):
    """Cut a PBF between two blocks: length, header with type and data size, data."""
    position, starts = 0, []
    while position < len(body):
        starts.append(position)
        size = int.from_bytes(body[position:position + 4], 'big')
        header = body[position + 4:position + 4 + size]
        field = 2 + header[1]  # Skip the type; the data size varint follows its 0x18 tag.
        assert header[0] == 0x0a and header[field] == 0x18
        data = sum((byte & 0x7f) << 7 * i for i, byte in enumerate(header[field + 1:]))
        position += 4 + size + data
    assert position == len(body)
    return body[:starts[-1]]


def upstream(body, headers, *checksum_bodies):
    """Serve an extract and, in turn, checksum files made for the given bodies (default: its own)."""
    sums = [hashlib.md5(b).hexdigest() for b in checksum_bodies or [body]]

    def fetcher(url):
        if url == updater.URL:
            return body, headers
        assert url == updater.CHECKSUMS
        value = sums.pop(0) if len(sums) > 1 else sums[0]
        return f'{"0" * 32}  Tallinn.osm.gz\n{value} Tallinn.osm.pbf\n'.encode(), {}
    return fetcher


OLD, NEW = extract({'highway': 'footway'}), extract({'highway': 'path'})


class WalkUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'project'
        (self.root / 'data/source').mkdir(parents=True)
        sha = hashlib.sha256(OLD).hexdigest()
        (self.root / updater.PBF).write_bytes(OLD)
        (self.root / updater.RECEIPT).write_text(json.dumps({'sha256': sha}))
        (self.root / 'project.yaml').write_text(yaml.safe_dump({'other': 'retained', 'sources': {
            'gtfs': {'pin': {'sha256': 'untouched'}},
            'walk_osm': {'source_url': updater.URL, 'license': {'name': 'ODbL'},
                         'access': {'request_spec': 'retained', 'file': {'name': 'tallinn-walk.osm.pbf', 'size_bytes': 1}},
                         'version': {'identifier': sha, 'published_at': 'old'},
                         'pin': {'class': 'local_snapshot', 'path': updater.PBF, 'sha256': 'sha256:' + sha}}}}))

    def files(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def update(self, body, headers=HEADERS):
        with contextlib.redirect_stdout(io.StringIO()):
            return updater.update(self.root, upstream(body, headers), lambda: NOW, lambda seconds: None)

    def test_new_extract_is_repinned_with_its_actual_hash_size_and_dates(self):
        sha = hashlib.sha256(NEW).hexdigest()
        self.assertEqual(self.update(NEW), sha)
        self.assertEqual((self.root / updater.PBF).read_bytes(), NEW)
        project = yaml.safe_load((self.root / 'project.yaml').read_text())
        source = project['sources']['walk_osm']
        self.assertEqual(project['other'], 'retained')
        self.assertEqual(project['sources']['gtfs']['pin']['sha256'], 'untouched')
        self.assertEqual(source['license']['name'], 'ODbL')
        self.assertEqual(source['access']['request_spec'], 'retained')
        self.assertEqual(source['access']['retrieved_at'], NOW.isoformat())
        self.assertEqual(source['access']['file'], {'name': 'tallinn-walk.osm.pbf', 'size_bytes': len(NEW)})
        self.assertEqual(source['pin']['sha256'], 'sha256:' + sha)
        self.assertEqual(source['pin']['captured_at'], NOW.isoformat())
        self.assertEqual(source['version'], {'identifier': sha, 'published_at': HEADERS['last-modified']})
        self.assertEqual(json.loads((self.root / updater.RECEIPT).read_text()), {
            'url': updater.URL, 'retrieved_at': NOW.isoformat(), 'sha256': sha,
            'headers': {'Content-Type': 'application/x-pbf', 'ETag': '"new"',
                        'Last-Modified': HEADERS['last-modified'], 'Content-Length': '123'}})
        self.assertEqual({str(p) for p in self.files()}, {'project.yaml', updater.PBF, updater.RECEIPT})

    def test_unchanged_extract_writes_nothing(self):
        before = self.files()
        self.assertIsNone(self.update(OLD))
        self.assertEqual(self.files(), before)

    def test_unreadable_extract_leaves_all_project_files_untouched(self):
        before = self.files()
        for body in [b'', b'<html>Not an extract</html>', NEW[:-20], extract({'building': 'yes'})]:
            with self.subTest(size=len(body)), self.assertRaises(ValueError):
                self.update(body)
            self.assertEqual(self.files(), before)

    def stopped(self, message, fetcher):
        """The update must fail with this message and leave every file alone; return the waits."""
        before, waits = self.files(), []
        with self.assertRaisesRegex((ValueError, OSError), message), contextlib.redirect_stdout(io.StringIO()):
            updater.update(self.root, fetcher, lambda: NOW, waits.append)
        self.assertEqual(self.files(), before)
        return waits

    def test_extract_cut_between_blocks_is_stopped_by_the_published_checksum(self):
        whole = extract({'highway': 'path'})
        cut = without_last_block(whole)
        path = self.root.parent / 'cut.osm.pbf'
        path.write_bytes(cut)
        self.assertEqual(updater.count_objects(path), {'nodes': 3, 'ways': 1, 'highways': 1, 'relations': 0})
        waits = self.stopped('published checksum', upstream(cut, {'content-length': str(len(cut))}, whole))
        self.assertEqual(len(waits), updater.ATTEMPTS - 1)

    def test_extract_published_between_the_two_downloads_is_retried(self):
        with contextlib.redirect_stdout(io.StringIO()):
            sha = updater.update(self.root, upstream(NEW, HEADERS, OLD, NEW), lambda: NOW, lambda seconds: None)
        self.assertEqual(sha, hashlib.sha256(NEW).hexdigest())

    def test_missing_or_unusable_checksum_file_stops_the_update(self):
        md5 = hashlib.md5(NEW).hexdigest()
        for text in ['', '<html>Not found</html>', f'{md5}  Tallinn.osm.gz\n', f'{md5} other-Tallinn.osm.pbf\n',
                     f'{md5[:-1]} Tallinn.osm.pbf\n', f'{md5} Tallinn.osm.pbf\n' * 2]:
            with self.subTest(text=text):
                self.stopped('no single entry', lambda url: (NEW, HEADERS) if url == updater.URL else (text.encode(), {}))

        def missing(url):
            if url == updater.CHECKSUMS:
                raise OSError('HTTP Error 404')
            return NEW, HEADERS
        self.stopped('404', missing)

    def test_both_checksum_line_formats_are_read(self):
        for spaces in [' ', '  ']:
            self.assertEqual(updater.published_md5(f'{"a" * 32}{spaces}Tallinn.osm.pbf\n'), 'a' * 32)

    def test_partial_extract_with_a_correct_checksum_is_stopped(self):
        full = {'nodes': 100, 'ways': 100, 'relations': 100}
        (self.root / updater.PBF).write_bytes(extract({'highway': 'path'}, **full))
        for kind in full:
            for count in [98, 97, 0] if kind != 'nodes' else [98, 97]:
                with self.subTest(kind=kind, count=count):
                    partial = extract({'highway': 'path'}, **{**full, kind: count})
                    self.stopped(f'{count} {kind}; the pinned one has 100', upstream(partial, HEADERS))
        self.stopped('0 highways', upstream(extract({'building': 'yes'}, **full), HEADERS))
        # Cut before the relations, as BBBike would publish it: a correct checksum does not help.
        self.stopped('0 relations', upstream(without_last_block(extract({'highway': 'path'}, **full)), HEADERS))
        self.assertTrue(self.update(extract({'highway': 'path'}, **{**full, 'ways': 99})))

    def test_network_failure_leaves_all_project_files_untouched(self):
        before = self.files()
        with self.assertRaises(OSError):
            updater.update(self.root, mock.Mock(side_effect=OSError('Unavailable')), lambda: NOW)
        self.assertEqual(self.files(), before)

    def test_workflow_output_tells_later_steps_whether_the_source_changed(self):
        output = self.root.parent / 'github-output'
        for body, expected in [(OLD, 'changed=false\nsha256=\n'),
                               (NEW, f'changed=true\nsha256={hashlib.sha256(NEW).hexdigest()}\n')]:
            output.write_text('')
            with mock.patch.dict(os.environ, GITHUB_OUTPUT=str(output)), contextlib.redirect_stdout(io.StringIO()):
                updater.main(['--root', str(self.root)], upstream(body, HEADERS))
            self.assertEqual(output.read_text(), expected)


class FetchTests(unittest.TestCase):
    def serve(self, length, body):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                if length is not None:
                    self.send_header('Content-Length', str(length))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        server = HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f'http://127.0.0.1:{server.server_port}/'

    def test_complete_download_is_returned(self):
        body, headers = updater.fetch(self.serve(len(NEW), NEW))
        self.assertEqual(body, NEW)
        self.assertEqual(headers['content-length'], str(len(NEW)))

    def test_connection_dropped_midway_is_an_error(self):
        for length in [len(NEW) + 1, None]:
            with self.subTest(length=length), self.assertRaisesRegex(ValueError, 'Incomplete'):
                updater.fetch(self.serve(length, NEW))


if __name__ == '__main__':
    unittest.main()
