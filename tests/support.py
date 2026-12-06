import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler

from desk.reconcile import LinkUnavailable
from projection.screen import initialize_screen_database, make_screen_handler
from projection.stage import HttpScreenLink, ProjectionContext
from viewer.http_service import DatabaseStartLink, initialize_database, make_handler


_SAMPLE_DIR = Path(__file__).resolve().parents[1] / 'samples'


def sample(name):
    return json.loads((_SAMPLE_DIR / (name + '.json')).read_text(encoding='utf-8'))


@dataclass
class DeliveryGate:
    request_id: str
    phase: str
    entered: threading.Event = field(default_factory=threading.Event)
    released: threading.Event = field(default_factory=threading.Event)


class ControlledLink(DatabaseStartLink):
    """Gate delivery and visibility while retaining the actual viewer database operations."""

    def __init__(self, path):
        super().__init__(path)
        self._lock = threading.Lock()
        self._gate = None
        self._loss = {}
        self._hidden = set()

    def lose_once(self, request_id, phase):
        with self._lock:
            self._loss[request_id] = phase
            self._hidden.add(request_id)

    def restore_lookup(self, request_id):
        with self._lock:
            self._hidden.discard(request_id)

    def install_gate(self, gate):
        with self._lock:
            if self._gate is not None:
                raise AssertionError('One delivery gate is already armed')
            self._gate = gate

    def start(self, session, request_id, axis, target):
        with self._lock:
            loss = self._loss.pop(request_id, None)
            gate = self._gate if self._gate and self._gate.request_id == request_id else None
            if gate is not None:
                self._gate = None
        self._pause(gate, 'before')
        if loss == 'before':
            raise LinkUnavailable('Delivery interrupted before the viewer transaction')
        result = super().start(session, request_id, axis, target)
        self._pause(gate, 'after')
        if loss == 'after':
            raise LinkUnavailable('Reply interrupted after the viewer transaction')
        return result

    @staticmethod
    def _pause(gate, phase):
        if gate is not None and gate.phase == phase:
            gate.entered.set()
            if not gate.released.wait(10):
                raise RuntimeError('Timed out waiting for the test delivery gate')

    def lookup(self, session, request_id):
        with self._lock:
            if request_id in self._hidden:
                raise LinkUnavailable('Viewer start lookup is temporarily unavailable')
        return super().lookup(session, request_id)


class Lab:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory(prefix='microscope-')
        self.path = Path(self.temp.name) / 'lesson.sqlite3'
        self.server = None

    def __enter__(self):
        try:
            self.start()
        except BaseException:
            self.temp.cleanup()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self.stop()
        finally:
            self.temp.cleanup()

    def start(self):
        initialize_database(self.path)
        self.link = ControlledLink(self.path)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.path, self.link))
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02},
                                       daemon=True)
        self.thread.start()

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.thread.join(timeout=5)
            self.server.server_close()
            self.server = None
            if self.thread.is_alive():
                raise AssertionError('HTTP server did not stop')

    def restart(self):
        self.stop()
        self.start()

    def call(self, method, path, *, payload=None, query=None, expect=200):
        url = self.url + path
        if query is not None:
            url += '?' + urlencode(query)
        data = None if payload is None else json.dumps(payload).encode('utf-8')
        request = Request(url, data=data, method=method, headers={'Content-Type': 'application/json'})
        opener = build_opener(ProxyHandler({}))
        try:
            response = opener.open(request, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            status = response.getcode()
            result = json.load(response)
        if status != expect:
            raise AssertionError(f'{method} {path}: expected HTTP {expect}, got {status}: {result}')
        return result

    def post(self, path, expect=200, **payload):
        return self.call('POST', path, payload=payload, expect=expect)

    def get(self, path, expect=200, **query):
        return self.call('GET', path, query=query, expect=expect)

    def freeze(self, session='weekend', **changes):
        lesson = sample('lesson')
        lesson.update(session=session, **changes)
        return self.post('/lessons', **lesson)['manifest']

    def prepare(self, session='weekend', **changes):
        self.post('/slides', **sample('slide'))
        manifest = self.freeze(session, **changes)
        self.post('/load', manifest=manifest)
        return manifest

    def move(self, request_id, axis, target, session='weekend', expect=200):
        return self.post('/moves', expect=expect, session=session, request_id=request_id, axis=axis, target=target)

    def status(self, request_id, session='weekend', expect=200):
        return self.get('/moves', expect=expect, session=session, request_id=request_id)

    def step(self, axis, session='weekend', expect=200):
        return self.post('/step', expect=expect, session=session, axis=axis)

    def view(self, session='weekend', expect=200):
        return self.get('/view', expect=expect, session=session)

    def close(self, receipt_id, session='weekend', expect=200):
        return self.post('/close', expect=expect, session=session, receipt_id=receipt_id)

    @contextmanager
    def hold_move(self, request_id, axis, target, *, phase, session='weekend', expect=200):
        gate = DeliveryGate(request_id, phase)
        self.link.install_gate(gate)
        with ThreadPoolExecutor(max_workers=1) as worker:
            reply = worker.submit(self.move, request_id, axis, target, session, expect)
            try:
                if not gate.entered.wait(5):
                    if reply.done():
                        reply.result()
                    raise AssertionError('The HTTP move did not reach its delivery gate')
                yield gate.released, reply
            finally:
                gate.released.set()


class HttpCase(unittest.TestCase):
    def setUp(self):
        self.lab = self.enterContext(Lab())


THREE_CELL_SLIDE = {
    'slide_id': 'three-cells', 'version': 'v1',
    'bounds': {'min_x': 0, 'max_x': 2, 'min_y': 0, 'max_y': 0},
    'observable': [[0, 0], [1, 0], [2, 0]],
}


def three_cell_lesson(session):
    return {'session': session, 'slide_id': 'three-cells', 'version': 'v1', 'origin': [0, 0],
            'route': [{'axis': 'x', 'start': [0, 0], 'end': [2, 0]}]}


class ProjectionLab:
    """In-process stage + screen pair wired over HTTP like the two-node fixture."""

    def __init__(self, policy='offer'):
        self.temp = tempfile.TemporaryDirectory(prefix='projection-lab-')
        root = Path(self.temp.name)
        self.stage_path = root / 'stage.sqlite3'
        self.screen_path = root / 'screen.sqlite3'
        self.policy = policy
        self.screen_link = HttpScreenLink(None)
        self.stage_server = None
        self.screen_server = None
        self.stage_thread = None
        self.screen_thread = None
        self.stage_url = None
        self.screen_url = None

    def __enter__(self):
        try:
            self.start_screen()
            self.start_stage()
        except BaseException:
            self.temp.cleanup()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self.stop()
        finally:
            self.temp.cleanup()

    @staticmethod
    def _serve(server):
        return threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02},
                                daemon=True)

    def start_screen(self):
        initialize_screen_database(self.screen_path)
        self.screen_server = ThreadingHTTPServer(('127.0.0.1', 0), make_screen_handler(self.screen_path))
        self.screen_url = f'http://127.0.0.1:{self.screen_server.server_port}'
        self.screen_link.origin = self.screen_url
        self.screen_thread = self._serve(self.screen_server)
        self.screen_thread.start()

    def start_stage(self):
        initialize_database(self.stage_path)
        projection = ProjectionContext(self.policy, self.screen_link)
        self.stage_server = ThreadingHTTPServer(('127.0.0.1', 0),
                                                make_handler(self.stage_path, projection=projection))
        self.stage_url = f'http://127.0.0.1:{self.stage_server.server_port}'
        self.stage_thread = self._serve(self.stage_server)
        self.stage_thread.start()

    @staticmethod
    def _halt(server, thread):
        if server is not None:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

    def stop_screen(self):
        self._halt(self.screen_server, self.screen_thread)
        self.screen_server = None

    def stop_stage(self):
        self._halt(self.stage_server, self.stage_thread)
        self.stage_server = None

    def stop(self):
        self.stop_stage()
        self.stop_screen()

    def restart_screen(self):
        self.stop_screen()
        self.start_screen()

    def restart_stage(self):
        self.stop_stage()
        self.start_stage()

    def call(self, base, method, path, *, payload=None, query=None, expect=200):
        url = (self.stage_url if base == 'stage' else self.screen_url) + path
        if query is not None:
            url += '?' + urlencode(query)
        data = None if payload is None else json.dumps(payload).encode('utf-8')
        request = Request(url, data=data, method=method, headers={'Content-Type': 'application/json'})
        opener = build_opener(ProxyHandler({}))
        try:
            response = opener.open(request, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            status = response.getcode()
            result = json.load(response)
        if status != expect:
            raise AssertionError(f'{method} {base} {path}: expected HTTP {expect}, got {status}: {result}')
        return result

    def stage(self, method, path, expect=200, **payload):
        return self.call('stage', method, path, payload=payload, expect=expect)

    def screen(self, method, path, expect=200, **payload):
        return self.call('screen', method, path, payload=payload, expect=expect)

    def stage_get(self, path, expect=200, **query):
        return self.call('stage', 'GET', path, query=query, expect=expect)

    def screen_get(self, path, expect=200, **query):
        return self.call('screen', 'GET', path, query=query, expect=expect)

    def prepare(self, session='tour'):
        self.stage('POST', '/slides', **THREE_CELL_SLIDE)
        manifest = self.stage('POST', '/lessons', **three_cell_lesson(session))['manifest']
        self.stage('POST', '/load', manifest=manifest)

    def enable(self, session='tour', expect=200):
        return self.stage('POST', '/projection', expect=expect, session=session)

    def hold(self, request_id, sequence, session='tour', expect=200):
        return self.stage('POST', '/projection/hold', expect=expect,
                          session=session, request_id=request_id, sequence=sequence)

    def offer(self, offer_id, session='tour', expect=200):
        return self.stage('POST', '/projection/offer', expect=expect,
                          session=session, offer_id=offer_id)

    def install(self, offer, session='tour', expect=200):
        return self.screen('POST', '/projection/install', expect=expect, session=session, offer=offer)

    def show(self, show_id, session='tour', expect=200):
        return self.screen('POST', '/projection/show', expect=expect, session=session, show_id=show_id)

    def receipts(self, session='tour'):
        return self.screen_get('/projection/receipts', session=session)['receipts']

    def reconcile(self, receipt, session='tour', expect=200):
        return self.stage('POST', '/projection/reconcile', expect=expect,
                          session=session, receipt=receipt)

    def projection(self, session='tour', expect=200):
        return self.stage_get('/projection', expect=expect, session=session)

    def close(self, receipt_id, session='tour', expect=200):
        return self.stage('POST', '/close', expect=expect, session=session, receipt_id=receipt_id)

    def walk(self, session='tour', target=2, request_id='R'):
        move = self.stage('POST', '/moves', session=session, request_id=request_id,
                          axis='x', target=target)
        assert move['status'] == 'started', move
        observations = []
        for _ in range(target):
            stepped = self.stage('POST', '/step', session=session, axis='x')
            observations.append(stepped['observation'])
        return observations


class ProjectionCase(unittest.TestCase):
    policy = 'offer'

    def setUp(self):
        self.lab = self.enterContext(ProjectionLab(self.policy))


def observation(sequence, x, y, request_id, axis):
    return {'sequence': sequence, 'center': [x, y], 'request_id': request_id, 'axis': axis}


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id,
        'input': inputs,
        'expected': expected,
        'actual': actual,
        'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': code_paths,
        'oracle': oracle,
    }, ensure_ascii=False, separators=(',', ':')), flush=True)
