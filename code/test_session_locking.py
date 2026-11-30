"""Session/camera concurrency tests: no physical camera access."""
import http.client
import json
import threading
import unittest
from unittest.mock import patch
import kiosk

BUSY = {"ok": False, "error": "Perangkat sedang digunakan. Tunggu sesi selesai."}


class CameraLockTests(unittest.TestCase):
    def test_capture_keeps_lock_through_finally_on_failure(self):
        import capture
        import sys
        from types import SimpleNamespace
        closing, finish, released, warmed = [threading.Event() for _ in range(4)]
        errors = []
        class Camera:
            def get(self, prop):
                return {1: 640, 2: 480, 3: 30}[prop]
            def isOpened(self):
                warmed.set()
                return True
            def read(self):
                if threading.current_thread().name == 'recording':
                    raise RuntimeError('acquisition failed')
                warmed.set()
                return False, None
            def release(self):
                released.set()
        class Landmarker:
            def close(self):
                closing.set()
                finish.wait(3)
        def run():
            try:
                capture.run_capture(1, 'unused', progress=False)
            except RuntimeError as exc:
                errors.append(str(exc))
        cv = SimpleNamespace(CAP_PROP_FPS=3, CAP_PROP_FRAME_WIDTH=1, CAP_PROP_FRAME_HEIGHT=2, VideoCapture=lambda _: Camera())
        with patch.dict(sys.modules, {'cv2': cv, 'mediapipe': SimpleNamespace()}), patch.object(capture, '_CAM_POOL', {(0, 640, 480): (Camera(), 0)}), patch.object(capture, 'pick_camera', return_value=0), patch.object(capture, 'make_landmarker', return_value=(Landmarker(), None)):
            worker = threading.Thread(target=run, name='recording')
            warm = threading.Thread(target=capture.get_camera)
            release = threading.Thread(target=capture.release_camera_pool)
            worker.start()
            try:
                self.assertTrue(closing.wait(2))
                warmed.clear()
                warm.start()
                self.assertFalse(warmed.wait(.15))
                release.start()
                self.assertFalse(released.wait(.15))
            finally:
                finish.set()
                for thread in (worker, warm, release):
                    if thread.ident:
                        thread.join(3)
                        self.assertFalse(thread.is_alive())
            self.assertEqual(errors, ['acquisition failed'])
            self.assertTrue(released.is_set())

    def test_warmup_blocks_direct_capture_and_pool_release(self):
        import capture
        import sys
        from types import SimpleNamespace
        entered, finish, capture_entered, released = [threading.Event() for _ in range(4)]
        errors = []
        class Camera:
            def get(self, prop):
                return {1: 640, 2: 480, 3: 30}[prop]
            def read(self):
                first = not entered.is_set()
                entered.set()
                if first and not finish.wait(3):
                    raise RuntimeError('barrier timeout')
                return False, None
            def isOpened(self):
                return True
            def release(self):
                released.set()
        cv = SimpleNamespace(VideoCapture=lambda _: Camera(), CAP_PROP_FRAME_WIDTH=1,
                             CAP_PROP_FRAME_HEIGHT=2, CAP_PROP_FPS=3)
        def landmarker(_):
            capture_entered.set()
            raise RuntimeError('stop before acquisition')
        def run():
            try:
                capture.run_capture(1, 'unused', progress=False)
            except RuntimeError as exc:
                errors.append(str(exc))
        with patch.dict(sys.modules, {'cv2': cv, 'mediapipe': SimpleNamespace()}), patch.object(capture, '_CAM_POOL', {}), patch.object(capture, 'pick_camera', return_value=0), patch.object(capture, 'make_landmarker', side_effect=landmarker):
            warm = threading.Thread(target=capture.get_camera)
            recording = threading.Thread(target=run)
            release = threading.Thread(target=capture.release_camera_pool)
            warm.start()
            try:
                self.assertTrue(entered.wait(2))
                recording.start()
                release.start()
                self.assertFalse(capture_entered.wait(.15), 'capture entered during warmup')
                self.assertFalse(released.is_set(), 'pool released during warmup')
            finally:
                finish.set()
                for t in (warm, recording, release):
                    if t.ident:
                        t.join(3)
                        self.assertFalse(t.is_alive())
            self.assertTrue(capture_entered.is_set())
            self.assertEqual(errors, ['stop before acquisition'])
            capture.release_camera_pool()


class SessionHTTPTests(unittest.TestCase):
    def setUp(self):
        from session_guard import SessionGuard
        p = patch.object(kiosk, '_SESSION_GUARD', SessionGuard())
        p.start()
        self.addCleanup(p.stop)
        self.server = kiosk.make_server('127.0.0.1', 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 3)
        self.addCleanup(self.server.shutdown)
        p = patch.object(kiosk.capture_mod, 'get_camera', side_effect=AssertionError('physical camera forbidden'))
        p.start()
        self.addCleanup(p.stop)

    def request(self, path, payload=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            conn.request('GET' if payload is None else 'POST', path,
                         None if payload is None else json.dumps(payload),
                         {'Content-Type': 'application/json'})
            res = conn.getresponse()
            return res.status, json.loads(res.read())
        finally:
            conn.close()

    def claim(self, token='owner-a'):
        return self.request('/api/session/claim', {'owner_token': token})

    def test_completion_releases_before_response_projection(self):
        for failure in (False, True):
            self.assertEqual(self.claim()[0], 200)
            def run(payload):
                if failure:
                    raise RuntimeError('deliberate failure')
                return {'valid': True, 'record_id': 'fixture.json'}
            def projection(*args):
                self.assertTrue(self.server.session_guard.claim('next'))
                return {}
            with patch.object(kiosk, 'run_session', side_effect=run), patch.object(kiosk.results_store, 'read_record', side_effect=projection), patch.object(kiosk.traceback, 'print_exc'):
                self.assertEqual(self.request('/api/session/complete', {'consent': True, 'owner_token': 'owner-a'})[0], 500 if failure else 200)
            self.assertEqual(self.claim('next')[0], 200)
            self.assertEqual(self.request('/api/session/release', {'owner_token': 'next'})[0], 200)

    def test_warmup_completion_renews_full_idle_lease(self):
        from session_guard import SessionGuard
        now = [0]
        self.server.session_guard = SessionGuard(clock=lambda: now[0])
        self.assertEqual(self.claim()[0], 200)
        done = threading.Event()
        original_finish = self.server.session_guard.finish
        def finished(*args, **kwargs):
            original_finish(*args, **kwargs)
            done.set()
        def warm():
            now[0] = 1000
        with patch.object(kiosk.capture_mod, 'get_camera', side_effect=warm), patch.object(self.server.session_guard, 'finish', side_effect=finished):
            self.assertEqual(self.request('/api/warmup-camera?owner_token=owner-a')[0], 200)
            self.assertTrue(done.wait(2))
        now[0] = 1059
        self.assertEqual(self.claim('next')[0], 409)
        now[0] = 1060
        self.assertEqual(self.claim('next')[0], 200)

    def test_warmup_thread_start_failure_releases_pin(self):
        start = threading.Thread.start
        def fail_warm(thread):
            if thread._target.__name__ == '_warm':
                raise RuntimeError('cannot spawn')
            return start(thread)
        self.assertEqual(self.claim()[0], 200)
        with patch.object(threading.Thread, 'start', fail_warm):
            self.assertEqual(self.request('/api/warmup-camera?owner_token=owner-a')[0], 500)
        self.assertEqual(self.claim('next')[0], 200)

    def test_response_to_disconnected_browser_does_not_raise(self):
        from unittest.mock import Mock
        handler = object.__new__(kiosk.Handler)
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.wfile = Mock()
        handler.wfile.write.side_effect = ConnectionAbortedError('browser left')
        handler._send(200, b'{}')
        self.assertTrue(handler.close_connection)

    def test_disconnect_does_not_unlock_blocked_completion(self):
        import socket
        entered, finish, done = threading.Event(), threading.Event(), threading.Event()
        response_done = threading.Event()
        original_post = kiosk.Handler.do_POST
        def post(handler):
            try:
                return original_post(handler)
            finally:
                if handler.path == '/api/session/complete':
                    response_done.set()
        def run(payload):
            entered.set()
            finish.wait(4)
            return {'valid': True, 'record_id': 'fixture.json'}
        original_finish = self.server.session_guard.finish
        def finished(*args, **kwargs):
            original_finish(*args, **kwargs)
            done.set()
        self.assertEqual(self.claim()[0], 200)
        body = json.dumps({'consent': True, 'owner_token': 'owner-a'}).encode()
        sock = socket.create_connection(('127.0.0.1', self.server.server_port), timeout=3)
        with patch.object(kiosk.Handler, 'do_POST', post), patch.object(kiosk, 'run_session', side_effect=run), patch.object(kiosk.results_store, 'read_record', return_value={}), patch.object(self.server.session_guard, 'finish', side_effect=finished):
            try:
                sock.sendall(b'POST /api/session/complete HTTP/1.1\r\nHost: localhost\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body)
                self.assertTrue(entered.wait(2))
                sock.shutdown(socket.SHUT_RDWR)
                sock.close()
                self.assertEqual(self.claim('owner-b'), (409, BUSY))
                self.assertEqual(self.request('/api/session/release', {'owner_token': 'owner-a'})[0], 200)
                self.assertEqual(self.claim('owner-b'), (409, BUSY))
            finally:
                sock.close()
                finish.set()
                self.assertTrue(done.wait(3))
                self.assertTrue(response_done.wait(3))
            self.assertEqual(self.claim('owner-b')[0], 200)

    def test_tokenless_completion_is_temporary_and_rejected_during_lease(self):
        with patch.object(kiosk, 'run_session', return_value={'valid': True, 'record_id': 'fixture.json'}) as run, patch.object(kiosk.results_store, 'read_record', return_value={}):
            self.assertEqual(self.request('/api/session/complete', {'consent': True})[0], 200)
            self.assertEqual(self.claim()[0], 200)
            for token in (None, '', 'other', []):
                self.assertEqual(self.request('/api/session/complete', {'consent': True, 'owner_token': token}), (409, BUSY))
            self.assertEqual(run.call_count, 1)

    def test_warmup_failure_unpins_and_retains_idle_owner(self):
        done = threading.Event()
        original_finish = self.server.session_guard.finish
        def finished(*args, **kwargs):
            original_finish(*args, **kwargs)
            done.set()
        self.assertEqual(self.claim()[0], 200)
        with patch.object(self.server.session_guard, 'finish', side_effect=finished):
            self.assertEqual(self.request('/api/warmup-camera?owner_token=owner-a')[0], 200)
            self.assertTrue(done.wait(2))
        self.assertEqual(self.claim('owner-b')[0], 409)
        self.assertEqual(self.request('/api/session/release', {'owner_token': 'owner-a'})[0], 200)
        self.assertEqual(self.claim('owner-b')[0], 200)

    def test_direct_server_uses_same_guard_as_make_server(self):
        from http.server import ThreadingHTTPServer
        server = ThreadingHTTPServer(('127.0.0.1', 0), kiosk.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.assertEqual(self.claim()[0], 200)
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
            try:
                conn.request('POST', '/api/session/claim', json.dumps({'owner_token': 'other'}))
                res = conn.getresponse()
                self.assertEqual((res.status, json.loads(res.read())), (409, BUSY))
            finally:
                conn.close()
        finally:
            self.request('/api/session/release', {'owner_token': 'owner-a'})
            server.shutdown()
            thread.join(3)
            server.server_close()

    def test_warmup_pins_before_spawn_and_defers_release(self):
        from session_guard import SessionGuard
        now = [0]
        self.server.session_guard = SessionGuard(clock=lambda: now[0])
        entered, finish, done = threading.Event(), threading.Event(), threading.Event()
        def warm():
            entered.set()
            finish.wait(3)
        original_finish = self.server.session_guard.finish
        def finished(*args, **kwargs):
            original_finish(*args, **kwargs)
            done.set()
        self.assertEqual(self.claim()[0], 200)
        self.assertEqual(self.request('/api/warmup-camera?owner_token=other'), (409, BUSY))
        self.assertEqual(self.request('/api/warmup-camera'), (409, BUSY))
        with patch.object(kiosk.capture_mod, 'get_camera', side_effect=warm), patch.object(self.server.session_guard, 'finish', side_effect=finished):
            try:
                self.assertEqual(self.request('/api/warmup-camera?owner_token=owner-a')[0], 200)
                self.assertTrue(entered.wait(2))
                now[0] = 1000
                self.assertEqual(self.request('/api/session/complete', {'consent': True, 'owner_token': 'owner-a'})[0], 409)
                self.assertEqual(self.request('/api/warmup-camera?owner_token=owner-a')[0], 409)
                self.assertEqual(self.request('/api/session/release', {'owner_token': 'owner-a'})[0], 200)
                self.assertEqual(self.claim('owner-b')[0], 409)
            finally:
                finish.set()
                self.assertTrue(done.wait(3))
        self.assertEqual(self.claim('owner-b')[0], 200)

    def test_completion_pins_owner_until_success_or_failure(self):
        from session_guard import SessionGuard
        for failure in (False, True):
            now = [0]
            self.server.session_guard = SessionGuard(clock=lambda: now[0])
            entered, finish = threading.Event(), threading.Event()
            responses = []
            def run(payload):
                entered.set()
                if not finish.wait(3):
                    raise AssertionError('test barrier timed out')
                if failure:
                    raise RuntimeError('deliberate worker failure')
                return {'valid': True, 'record_id': 'fixture.json'}
            self.assertEqual(self.claim()[0], 200)
            payload = {'consent': True, 'owner_token': 'owner-a'}
            with patch.object(kiosk, 'run_session', side_effect=run), patch.object(kiosk.results_store, 'read_record', return_value={}):
                worker = threading.Thread(target=lambda: responses.append(self.request('/api/session/complete', payload)))
                worker.start()
                try:
                    self.assertTrue(entered.wait(2))
                    now[0] = 1000
                    self.assertEqual(self.claim('owner-b'), (409, BUSY))
                    self.assertEqual(self.request('/api/session/release', {'owner_token': 'owner-a'})[0], 200)
                    self.assertEqual(self.claim('owner-b')[0], 409)
                    for token in ('owner-a', 'owner-b', None):
                        self.assertEqual(self.request('/api/session/complete', dict(payload, owner_token=token)), (409, BUSY))
                    self.assertEqual(self.request('/api/session/complete', {'consent': False})[0], 400)
                finally:
                    finish.set()
                    worker.join(3)
                self.assertFalse(worker.is_alive())
                self.assertEqual(responses[0][0], 500 if failure else 200)
                self.assertEqual(self.claim('owner-b')[0], 200)

    def test_lease_heartbeat_expiry_and_idle_release(self):
        from session_guard import SessionGuard
        now = [0.0]
        self.server.session_guard = SessionGuard(clock=lambda: now[0])
        self.assertEqual(self.claim()[0], 200)
        now[0] = 59
        self.assertEqual(self.request('/api/session/heartbeat', {'owner_token': 'owner-a'})[0], 200)
        now[0] = 61
        self.assertEqual(self.claim('owner-b')[0], 409)
        self.assertEqual(self.request('/api/session/release', {'owner_token': 'owner-b'})[0], 409)
        now[0] = 119
        self.assertEqual(self.request('/api/session/heartbeat', {'owner_token': 'owner-a'})[0], 409)
        self.assertEqual(self.claim('owner-b')[0], 200)
        self.assertEqual(self.request('/api/session/release', {'owner_token': 'owner-b'})[0], 200)
        self.assertEqual(self.claim()[0], 200)
        for token in (None, '', [], 'other'):
            self.assertEqual(self.request('/api/session/heartbeat', {'owner_token': token})[0], 409)

    def test_claim_is_idempotent_and_exclusive_between_http_clients(self):
        self.assertEqual(self.claim(), (200, {'ok': True}))
        self.assertEqual(self.claim(), (200, {'ok': True}))
        self.assertEqual(self.claim('owner-b'), (409, BUSY))
