from tests.support import HttpCase, observation


class ReceiptTests(HttpCase):
    def test_start_reply_lost(self):
        self.lab.prepare()
        self.assertEqual(self.lab.move('Y', 'y', 3)['status'], 'started')
        self.assertEqual(self.lab.move('H', 'x', 3), {'status': 'waiting'})
        self.lab.step('y')
        self.lab.step('y')
        self.lab.link.lose_once('H', 'after')
        self.assertEqual(self.lab.move('H', 'x', 3), {'status': 'pending'})
        self.assertEqual(self.lab.status('H'), {'status': 'pending'})
        self.assertEqual(self.lab.view()['active'], [
            {'axis': 'x', 'request_id': 'H', 'target': 3},
            {'axis': 'y', 'request_id': 'Y', 'target': 3},
        ])
        self.assertEqual(self.lab.step('x')['observation'], observation(3, 1, 2, 'H', 'x'))
        self.assertEqual(self.lab.move('H', 'x', 2, expect=409)['error'], 'move_conflict')
        self.lab.restart()
        first = self.lab.status('H')
        self.assertEqual(first, {'status': 'started', 'receipt': {
            'session': 'weekend', 'request_id': 'H', 'axis': 'x', 'target': 3,
            'center': [0, 2], 'start_sequence': 2,
        }})
        self.assertEqual(self.lab.move('H', 'x', 3), first)
        self.assertEqual(self.lab.step('y')['observation'], observation(4, 1, 3, 'Y', 'y'))
        self.assertEqual(self.lab.step('x')['observation'], observation(5, 2, 3, 'H', 'x'))
        self.assertEqual(self.lab.step('x')['observation'], observation(6, 3, 3, 'H', 'x'))
        self.assertEqual(self.lab.move('H', 'x', 3), first)
        self.assertEqual(self.lab.step('x')['status'], 'idle')
        record = self.lab.close('held-reply')['record']
        self.assertEqual([entry['request_id'] for entry in record['walk']], ['Y', 'Y', 'H', 'Y', 'H', 'H'])

    def test_request_lost_before_submit(self):
        self.lab.prepare()
        self.lab.move('Y+', 'y', 3)
        self.assertEqual(self.lab.move('H', 'x', 3), {'status': 'waiting'})
        self.lab.step('y')
        self.lab.step('y')
        self.lab.link.lose_once('H', 'before')
        self.assertEqual(self.lab.move('H', 'x', 3), {'status': 'pending'})
        self.assertEqual(self.lab.status('H'), {'status': 'pending'})
        self.assertEqual(self.lab.view()['active'], [{'axis': 'y', 'request_id': 'Y+', 'target': 3}])
        self.assertEqual(self.lab.step('x')['status'], 'idle')
        self.lab.step('y')
        self.assertEqual(self.lab.move('Y-', 'y', 0)['receipt']['start_sequence'], 2)
        self.lab.link.restore_lookup('H')
        self.assertEqual(self.lab.status('H'), {'status': 'pending'})
        self.assertEqual(self.lab.move('H', 'x', 3), {'status': 'waiting'})
        for _ in range(3):
            self.lab.step('y')
        first = self.lab.move('H', 'x', 3)
        self.assertEqual(first['receipt']['start_sequence'], 3)
        self.assertEqual(first['receipt']['center'], [0, 0])
        self.assertEqual(self.lab.move('H', 'x', 3), first)
        self.assertEqual(self.lab.step('x')['observation'], observation(7, 1, 0, 'H', 'x'))

    def test_late_wait_does_not_replace_start_receipt(self):
        self.lab.prepare()
        self.lab.move('Y', 'y', 3)
        with self.lab.hold_move('H', 'x', 3, phase='after') as (release, future):
            self.lab.step('y')
            self.lab.step('y')
            first = self.lab.move('H', 'x', 3)
            self.assertEqual(first['status'], 'started')
            self.assertEqual(first['receipt']['center'], [0, 2])
            release.set()
            self.assertEqual(future.result(timeout=5), first)
        self.assertEqual(self.lab.status('H'), first)

    def test_late_wait_does_not_replace_new_pending_attempt(self):
        self.lab.prepare()
        self.lab.move('Y', 'y', 3)
        with self.lab.hold_move('H', 'x', 3, phase='after') as (release, future):
            self.lab.step('y')
            self.lab.step('y')
            self.lab.link.lose_once('H', 'before')
            self.assertEqual(self.lab.move('H', 'x', 3), {'status': 'pending'})
            release.set()
            self.assertEqual(future.result(timeout=5), {'status': 'pending'})
        self.lab.link.restore_lookup('H')
        self.assertEqual(self.lab.status('H'), {'status': 'pending'})
        self.assertEqual(self.lab.move('H', 'x', 3)['status'], 'started')

    def test_unknown_request(self):
        self.assertEqual(self.lab.status('unknown', expect=404)['error'], 'not_found')
        self.lab.prepare()
        self.assertEqual(self.lab.status('unknown', expect=404)['error'], 'not_found')
        self.assertEqual(self.lab.status('unknown', session='absent', expect=404)['error'], 'not_found')
