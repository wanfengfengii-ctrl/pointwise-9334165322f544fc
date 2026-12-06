from tests.support import HttpCase, sample


class PreparationTests(HttpCase):
    def test_repeat_slide_and_freeze(self):
        slide = sample('slide')
        self.assertEqual(self.lab.post('/slides', **slide),
                         {'status': 'registered', 'slide_id': 'pond', 'version': 'v1'})
        reordered = list(reversed(slide['observable'])) + [[1, 0], [1, 0]]
        repeated = self.lab.post('/slides', **{**slide, 'observable': reordered})
        self.assertEqual(repeated, {'status': 'reused', 'slide_id': 'pond', 'version': 'v1'})
        lesson = sample('lesson')
        frozen = self.lab.post('/lessons', **lesson)
        self.assertEqual(frozen, {'status': 'frozen', 'manifest': lesson})
        self.assertEqual(self.lab.post('/lessons', **lesson), frozen)
        conflict = self.lab.post('/lessons', expect=409, **{**lesson, 'route': []})
        self.assertEqual(conflict['error'], 'lesson_conflict')
        self.assertEqual(self.lab.post('/load', manifest=frozen['manifest'])['center'], [0, 0])

    def test_version_conflict(self):
        slide = sample('slide')
        self.lab.post('/slides', **slide)
        changed = [cell for cell in slide['observable'] if cell != [1, 0]]
        error = self.lab.post('/slides', expect=409, **{**slide, 'observable': changed})
        self.assertEqual(error['error'], 'version_conflict')
        manifest = self.lab.freeze(route=[{'axis': 'x', 'start': [0, 0], 'end': [2, 0]}])
        self.assertEqual(manifest['route'][0]['end'], [2, 0])

    def test_repeat_initialization(self):
        slide = sample('slide')
        self.lab.post('/slides', **slide)
        custom = {**slide, 'version': 'custom', 'observable': [[0, 0], [1, 0]]}
        self.lab.post('/slides', **custom)
        original = self.lab.freeze(session='custom-session', version='custom', route=[])
        self.lab.restart()
        self.assertEqual(self.lab.post('/slides', **slide)['status'], 'reused')
        self.assertEqual(self.lab.post('/slides', **custom)['status'], 'reused')
        loaded = self.lab.post('/load', manifest=original)
        self.assertEqual((loaded['version'], loaded['center']), ('custom', [0, 0]))
        self.assertEqual(self.lab.move('custom-X', 'x', 1, session='custom-session')['status'], 'started')
        self.assertEqual(self.lab.step('x', session='custom-session')['observation']['center'], [1, 0])

    def test_blank_in_middle(self):
        self.lab.post('/slides', **sample('slide'))
        lesson = {**sample('lesson'), 'origin': [0, 1],
                  'route': [{'axis': 'x', 'start': [0, 1], 'end': [3, 1]}]}
        response = self.lab.post('/lessons', expect=422, **lesson)
        self.assertEqual(response['error'], 'route_rejected')
        self.assertEqual(response['issue'], {'code': 'blank_cell', 'segment': 1, 'cell': [2, 1]})
        self.assertEqual(self.lab.post('/load', expect=404, manifest=lesson)['error'], 'not_found')
        self.assertEqual(self.lab.freeze(route=[])['origin'], [0, 0])

    def test_first_blank_follows_reverse_direction(self):
        slide = sample('slide')
        slide['observable'].remove([1, 1])
        self.lab.post('/slides', **slide)
        route = [{'axis': 'x', 'start': [3, 1], 'end': [0, 1]}]
        lesson = {**sample('lesson'), 'origin': [3, 1], 'route': route}
        failure = self.lab.post('/lessons', expect=422, **lesson)
        self.assertEqual(failure['issue'], {'code': 'blank_cell', 'segment': 1, 'cell': [2, 1]})

    def test_missing_version_and_blank_origin(self):
        lesson = sample('lesson')
        self.assertEqual(self.lab.post('/lessons', expect=404, **lesson)['error'], 'not_found')
        self.lab.post('/slides', **sample('slide'))
        response = self.lab.post('/lessons', expect=422, **{**lesson, 'origin': [2, 1], 'route': []})
        self.assertEqual(response['issue'], {'code': 'blank_cell', 'segment': None, 'cell': [2, 1]})
        empty = {**sample('slide'), 'version': 'empty', 'observable': []}
        self.assertEqual(self.lab.post('/slides', **empty)['status'], 'registered')
        response = self.lab.post('/lessons', expect=422, **{**lesson, 'version': 'empty', 'route': []})
        self.assertEqual(response['issue']['cell'], [0, 0])

    def test_bad_bound_mask_and_disconnected_route(self):
        slide = sample('slide')
        for changes in ({'observable': [[4, 0]]}, {'observable': [[True, 0]]},
                        {'bounds': {**slide['bounds'], 'min_x': 4}}):
            with self.subTest(changes=changes):
                error = self.lab.post('/slides', expect=400, **{**slide, **changes})
                self.assertEqual(error['error'], 'invalid_request')
        self.assertEqual(self.lab.post('/slides', **slide)['status'], 'registered')
        route = [{'axis': 'x', 'start': [1, 0], 'end': [2, 0]}]
        response = self.lab.post('/lessons', expect=422, **{**sample('lesson'), 'route': route})
        self.assertEqual(response['issue'], {'code': 'discontinuous_route', 'segment': 1, 'cell': [1, 0]})
        diagonal = [{'axis': 'x', 'start': [0, 0], 'end': [1, 1]}]
        response = self.lab.post('/lessons', expect=422, **{**sample('lesson'), 'route': diagonal})
        self.assertEqual(response['issue']['code'], 'not_axis_aligned')
