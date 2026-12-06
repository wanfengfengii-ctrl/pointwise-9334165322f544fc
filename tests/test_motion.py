from tests.support import HttpCase, observation, sample


class MotionTests(HttpCase):
    def test_single_axis(self):
        self.lab.prepare()
        move = self.lab.move('H', 'x', 2)
        self.assertEqual(move, {'status': 'started', 'receipt': {
            'session': 'weekend', 'request_id': 'H', 'axis': 'x', 'target': 2,
            'center': [0, 0], 'start_sequence': 1,
        }})
        self.assertEqual(self.lab.step('x')['observation'], observation(1, 1, 0, 'H', 'x'))
        self.assertEqual(self.lab.step('x')['observation'], observation(2, 2, 0, 'H', 'x'))
        self.assertEqual(self.lab.view()['center'], [2, 0])
        self.assertEqual(self.lab.view()['active'], [])
        self.assertEqual(self.lab.status('H'), move)

    def test_pinned_version_repeat_load_and_load_conflict(self):
        self.assertEqual(self.lab.view(expect=404)['error'], 'not_found')
        slide = sample('slide')
        self.lab.post('/slides', **slide)
        manifest = self.lab.freeze()
        version_two = [cell for cell in slide['observable'] if cell != [1, 0]]
        self.lab.post('/slides', **{**slide, 'version': 'v2', 'observable': version_two})
        other = self.lab.freeze('second', version='v2', route=[])
        forged = {**manifest, 'version': 'v2'}
        self.assertEqual(self.lab.post('/load', expect=409, manifest=forged)['error'], 'manifest_conflict')
        self.assertEqual(self.lab.post('/load', manifest=manifest)['version'], 'v1')
        self.assertEqual(self.lab.view()['version'], 'v1')
        self.lab.move('H', 'x', 2)
        self.assertEqual(self.lab.step('x')['observation']['center'], [1, 0])
        repeated = self.lab.post('/load', manifest=manifest)
        self.assertEqual(repeated['center'], [1, 0])
        self.assertEqual(repeated['active'], [{'axis': 'x', 'request_id': 'H', 'target': 2}])
        self.assertEqual(self.lab.post('/load', expect=409, manifest=other)['error'], 'viewer_busy')
        self.assertEqual(self.lab.step('x')['observation'], observation(2, 2, 0, 'H', 'x'))
        self.lab.close('first-record')
        self.assertEqual(self.lab.post('/load', manifest=other)['version'], 'v2')
        self.assertEqual(self.lab.move('H', 'x', 2, session='second'), {'status': 'waiting'})

    def test_zero_distance_no_active_step_and_invalid_request(self):
        self.lab.prepare()
        for axis, target in [('diagonal', 1), ('x', 4), ('x', True)]:
            with self.subTest(axis=axis, target=target):
                self.assertEqual(self.lab.move('Z', axis, target, expect=400)['error'], 'invalid_request')
                self.assertEqual(self.lab.status('Z', expect=404)['error'], 'not_found')
        receipt = self.lab.move('Z', 'x', 0)
        self.assertEqual(receipt['status'], 'started')
        self.assertEqual(receipt['receipt']['start_sequence'], 1)
        self.assertEqual(self.lab.view()['active'], [])
        self.assertEqual(self.lab.step('x'), {'status': 'idle', 'center': [0, 0]})
        self.assertEqual(self.lab.move('Z', 'x', 0), receipt)
        record = self.lab.close('zero')['record']
        self.assertEqual((record['walk'], record['coverage'], record['through_sequence']), ([], [], 0))

    def test_overlap_waits_for_safe_suffix(self):
        expected_walks = {
            'x-first': [observation(1, 0, 1, 'Y', 'y'), observation(2, 0, 2, 'Y', 'y'),
                        observation(3, 1, 2, 'H', 'x'), observation(4, 1, 3, 'Y', 'y'),
                        observation(5, 2, 3, 'H', 'x'), observation(6, 3, 3, 'H', 'x')],
            'y-first': [observation(1, 0, 1, 'Y', 'y'), observation(2, 0, 2, 'Y', 'y'),
                        observation(3, 0, 3, 'Y', 'y'), observation(4, 1, 3, 'H', 'x'),
                        observation(5, 2, 3, 'H', 'x'), observation(6, 3, 3, 'H', 'x')],
        }
        for session, order in [('x-first', 'xyxx'), ('y-first', 'yxxx')]:
            with self.subTest(session=session):
                self.lab.prepare(session)
                vertical = self.lab.move('Y', 'y', 3, session)
                self.assertEqual(vertical['status'], 'started')
                self.assertEqual(self.lab.move('H', 'x', 3, session), {'status': 'waiting'})
                self.assertEqual(self.lab.status('H', session), {'status': 'waiting'})
                self.assertEqual(self.lab.step('x', session), {'status': 'idle', 'center': [0, 0]})
                walk = [self.lab.step('y', session)['observation']]
                self.assertEqual(self.lab.move('H', 'x', 3, session), {'status': 'waiting'})
                walk.append(self.lab.step('y', session)['observation'])
                self.assertEqual(self.lab.status('H', session), {'status': 'waiting'})
                self.assertEqual(self.lab.view(session)['active'], [{'axis': 'y', 'request_id': 'Y', 'target': 3}])
                horizontal = self.lab.move('H', 'x', 3, session)
                self.assertEqual(horizontal, {'status': 'started', 'receipt': {
                    'session': session, 'request_id': 'H', 'axis': 'x', 'target': 3,
                    'center': [0, 2], 'start_sequence': 2,
                }})
                self.assertEqual([track['axis'] for track in self.lab.view(session)['active']], ['x', 'y'])
                walk.extend(self.lab.step(axis, session)['observation'] for axis in order)
                self.assertEqual(walk, expected_walks[session])
                self.assertNotIn([2, 1], [entry['center'] for entry in walk])
                self.assertEqual(self.lab.status('H', session), horizontal)
                record = self.lab.close(session + '-record', session)['record']
                self.assertEqual(record['walk'], expected_walks[session])

    def test_same_position_after_reversal(self):
        for reverse in (False, True):
            session = 'returning' if reverse else 'resting'
            with self.subTest(reverse=reverse):
                self.lab.prepare(session)
                self.assertEqual(self.lab.move('Y+', 'y', 3, session)['status'], 'started')
                self.lab.step('y', session)
                self.lab.step('y', session)
                self.assertEqual(self.lab.view(session)['center'], [0, 2])
                with self.lab.hold_move('H', 'x', 3, phase='before', session=session) as (release, future):
                    self.assertEqual(self.lab.status('H', session), {'status': 'pending'})
                    self.assertEqual(self.lab.step('y', session)['observation']['center'], [0, 3])
                    if reverse:
                        self.assertEqual(self.lab.move('Y-', 'y', 0, session)['status'], 'started')
                    self.assertEqual(self.lab.view(session)['center'], [0, 3])
                    release.set()
                    result = future.result(timeout=5)
                if reverse:
                    self.assertEqual(result, {'status': 'waiting'})
                    self.assertEqual(self.lab.view(session)['active'], [{'axis': 'y', 'request_id': 'Y-', 'target': 0}])
                    for _ in range(3):
                        self.lab.step('y', session)
                else:
                    self.assertEqual(result['status'], 'started')
                    self.assertEqual(result['receipt']['center'], [0, 3])
                    for _ in range(3):
                        self.lab.step('x', session)
                self.assertEqual(self.lab.close(session, session)['status'], 'signed')

    def test_same_axis_waits_and_keeps_its_original_parameters(self):
        self.lab.prepare()
        self.assertEqual(self.lab.move('A', 'x', 1)['status'], 'started')
        self.assertEqual(self.lab.move('B', 'x', 2), {'status': 'waiting'})
        self.assertEqual(self.lab.move('B', 'x', 3, expect=409)['error'], 'move_conflict')
        self.assertEqual(self.lab.step('x')['observation'], observation(1, 1, 0, 'A', 'x'))
        self.assertEqual(self.lab.move('B', 'x', 2)['receipt']['center'], [1, 0])
        self.assertEqual(self.lab.step('x')['observation'], observation(2, 2, 0, 'B', 'x'))
