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


def extract(tags):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'extract.osm.pbf'
        writer = osmium.SimpleWriter(str(path))
        for i in range(1, 4):
            writer.add_node(osmium.osm.mutable.Node(id=i, location=(24.7 + i / 1000, 59.4)))
        writer.add_way(osmium.osm.mutable.Way(id=1, nodes=[1, 2, 3], tags=tags))
        writer.close()
        return path.read_bytes()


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
            return updater.update(self.root, lambda url: (body, headers), lambda: NOW)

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
                updater.main(['--root', str(self.root)], lambda url: (body, HEADERS))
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
