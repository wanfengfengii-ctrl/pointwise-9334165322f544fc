import unittest

from tests.support import HttpCase, observation, sample, scenario


class DayTests(HttpCase):
    def test_full_day(self):
        slide = sample('slide')
        registered = self.lab.post('/slides', **slide)
        self.assertEqual(registered['status'], 'registered')
        reused = self.lab.post('/slides', **slide)
        lesson = sample('lesson')
        frozen = self.lab.post('/lessons', **lesson)
        manifest = frozen['manifest']
        loaded = self.lab.post('/load', manifest=manifest)
        expected_version = {'status': 'reused', 'slide_id': 'pond', 'version': 'v1'}
        expected_origin = {'center': [0, 0], 'version': 'v1'}
        actual_origin = {'center': loaded['center'], 'version': loaded['version']}
        self.assertEqual(reused, expected_version)
        self.assertEqual(manifest, lesson)
        self.assertEqual(actual_origin, expected_origin)
        scenario('N1', {'slide': slide, 'lesson': lesson}, expected_version, reused,
                 expected_origin, actual_origin,
                 ['slide/catalog.py', 'lesson/proof.py', 'lesson/freeze.py', 'viewer/load.py'],
                 '第二次提交同一集合。清单起点是样例第一段的起格，版号来自首次登记。')

        vertical = self.lab.move('Y', 'y', 3)
        self.assertEqual(vertical['status'], 'started')
        early = self.lab.move('H', 'x', 3)
        self.assertEqual(early, {'status': 'waiting'})
        self.assertEqual(self.lab.close('weekend-record')['status'], 'closing_pending')
        walk = [self.lab.step('y')['observation'], self.lab.step('y')['observation']]
        resumed = self.lab.move('H', 'x', 3)
        self.assertEqual(resumed['status'], 'started')
        self.assertEqual(self.lab.status('H'), resumed)
        active = self.lab.view()['active']
        for axis in 'xyxx':
            walk.append(self.lab.step(axis)['observation'])
        expected_walk = [observation(1, 0, 1, 'Y', 'y'), observation(2, 0, 2, 'Y', 'y'),
                         observation(3, 1, 2, 'H', 'x'), observation(4, 1, 3, 'Y', 'y'),
                         observation(5, 2, 3, 'H', 'x'), observation(6, 3, 3, 'H', 'x')]
        self.assertEqual(walk, expected_walk)
        expected_start = {'early': 'waiting', 'resumed': 'started', 'center': [0, 2], 'active': ['x', 'y']}
        actual_start = {'early': early['status'], 'resumed': resumed['status'],
                        'center': resumed['receipt']['center'], 'active': [item['axis'] for item in active]}
        self.assertEqual(actual_start, expected_start)
        scenario('N4', {'excluded': [2, 1], 'y_target': 3, 'x_target': 3, 'step_order': 'yyxyxx'},
                 expected_start, actual_start, expected_walk, walk,
                 ['desk/admission.py', 'viewer/motion.py', 'desk/reconcile.py', 'viewer/progress.py'],
                 '初始组合能经过空白格。纵轴到 2 后只会停在第 2 或第 3 行。每步只改变被选轴一格。')

        self.assertEqual(self.lab.move('return', 'x', 1)['status'], 'started')
        walk.extend((self.lab.step('x')['observation'], self.lab.step('x')['observation']))
        signed = self.lab.close('weekend-record')['record']
        expected_walk.extend((observation(7, 2, 3, 'return', 'x'), observation(8, 1, 3, 'return', 'x')))
        expected_record = {
            'receipt_id': 'weekend-record', 'session': 'weekend', 'through_sequence': 8,
            'walk': expected_walk, 'coverage': [[0, 1], [0, 2], [1, 2], [1, 3], [2, 3], [3, 3]],
            'coverage_count': 6,
        }
        self.assertEqual(walk, expected_walk)
        self.assertEqual(signed, expected_record)
        self.lab.restart()
        read_back = self.lab.get('/records', receipt_id='weekend-record')['record']
        self.assertEqual(read_back, expected_record)
        scenario('N8', {'session': 'weekend', 'return_target': 1, 'step_order': 'yyxyxxxx'},
                 expected_record, signed, expected_record, read_back,
                 ['viewer/observations.py', 'close/cut.py', 'close/coverage.py', 'close/record.py', 'close/lookup.py'],
                 '折返重复访问 (2,3) 和 (1,3)，保留八次走格，覆盖为手列的六格。')


if __name__ == '__main__':
    unittest.main()
