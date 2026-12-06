from tests.support import HttpCase, observation


class CloseTests(HttpCase):
    def test_inflight_blocks_close(self):
        self.lab.prepare()
        start = self.lab.move('A', 'x', 2)
        self.assertEqual(start['status'], 'started')
        self.assertEqual(self.lab.step('x')['observation'], observation(1, 1, 0, 'A', 'x'))
        self.assertEqual(self.lab.close('book'), {'status': 'closing_pending', 'session': 'weekend'})
        self.assertEqual(self.lab.get('/records', expect=404, receipt_id='book')['error'], 'not_found')
        self.assertFalse(self.lab.view()['stopped'])
        self.assertEqual(self.lab.step('x')['observation'], observation(2, 2, 0, 'A', 'x'))
        record = self.lab.close('book')['record']
        self.assertEqual(record['through_sequence'], 2)
        self.assertEqual(record['walk'], [observation(1, 1, 0, 'A', 'x'), observation(2, 2, 0, 'A', 'x')])
        self.assertTrue(self.lab.view()['stopped'])
        self.assertEqual(self.lab.step('x', expect=409)['error'], 'session_stopped')

    def test_arrival_after_cut(self):
        self.lab.prepare()
        with self.lab.hold_move('late', 'x', 2, phase='before', expect=409) as (release, future):
            self.assertEqual(self.lab.status('late'), {'status': 'pending'})
            signed = self.lab.close('cut')
            self.assertEqual(signed['record']['through_sequence'], 0)
            release.set()
            self.assertEqual(future.result(timeout=5)['error'], 'session_stopped')
        self.assertEqual(self.lab.get('/records', receipt_id='cut'), {'record': signed['record']})
        self.assertEqual(self.lab.view()['active'], [])
        self.assertEqual(self.lab.view()['center'], [0, 0])
        self.assertEqual(self.lab.move('new', 'x', 2, expect=409)['error'], 'session_stopped')
        self.assertEqual(self.lab.status('new', expect=404)['error'], 'not_found')

    def test_revisit_and_read_record(self):
        self.lab.prepare()
        outward = self.lab.move('A', 'x', 2)
        self.assertEqual(outward['status'], 'started')
        self.lab.step('x')
        self.lab.step('x')
        self.assertEqual(self.lab.move('B', 'x', 0)['status'], 'started')
        self.lab.step('x')
        self.lab.step('x')
        signed = self.lab.close('book')
        expected = {
            'receipt_id': 'book', 'session': 'weekend', 'through_sequence': 4,
            'walk': [observation(1, 1, 0, 'A', 'x'), observation(2, 2, 0, 'A', 'x'),
                     observation(3, 1, 0, 'B', 'x'), observation(4, 0, 0, 'B', 'x')],
            'coverage': [[0, 0], [1, 0], [2, 0]], 'coverage_count': 3,
        }
        self.assertEqual(signed, {'status': 'signed', 'record': expected})
        self.lab.restart()
        self.assertEqual(self.lab.get('/records', receipt_id='book'), {'record': expected})
        self.assertEqual(self.lab.close('book'), signed)
        self.assertEqual(self.lab.status('A'), outward)
        self.assertEqual(self.lab.move('A', 'x', 2), outward)
        self.assertEqual(self.lab.close('book', session='other', expect=409)['error'], 'record_conflict')
        self.assertEqual(self.lab.close('other-book', expect=409)['error'], 'session_stopped')
        self.assertEqual(self.lab.get('/records', expect=404, receipt_id='other-book')['error'], 'not_found')

    def test_empty_walk_and_receipt_recovered_after_close(self):
        self.lab.prepare()
        self.lab.link.lose_once('zero', 'after')
        self.assertEqual(self.lab.move('zero', 'x', 0), {'status': 'pending'})
        self.assertEqual(self.lab.status('zero'), {'status': 'pending'})
        record = self.lab.close('empty')['record']
        self.assertEqual((record['walk'], record['coverage'], record['coverage_count']), ([], [], 0))
        self.lab.restart()
        receipt = self.lab.status('zero')
        self.assertEqual(receipt, {'status': 'started', 'receipt': {
            'session': 'weekend', 'request_id': 'zero', 'axis': 'x', 'target': 0,
            'center': [0, 0], 'start_sequence': 1,
        }})
        self.assertEqual(self.lab.move('zero', 'x', 0), receipt)
        self.assertEqual(self.lab.get('/records', receipt_id='empty'), {'record': record})
