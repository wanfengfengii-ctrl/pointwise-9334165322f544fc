import unittest

from tests.support import HttpCase, ProjectionCase


class EnableTests(ProjectionCase):
    def test_enable_reclaim_and_window(self):
        self.assertEqual(self.lab.projection(expect=404)['error'], 'not_found')
        self.assertEqual(self.lab.enable(expect=404)['error'], 'not_found')
        self.lab.prepare()
        first = self.lab.enable()
        self.assertEqual(first, {'status': 'enabled', 'session': 'tour', 'policy': 'offer'})
        self.assertEqual(self.lab.enable(), first)
        self.assertEqual(self.lab.projection()['policy'], 'offer')
        self.lab.walk()
        self.assertEqual(self.lab.enable(), first)

    def test_enable_after_first_step_conflicts(self):
        self.lab.prepare()
        self.lab.walk(target=1)
        conflict = self.lab.enable(expect=409)
        self.assertEqual(conflict['error'], 'projection_conflict')

    def test_enable_on_stopped_session_conflicts(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.close('record')
        self.assertEqual(self.lab.enable()['status'], 'enabled')
        self.lab.prepare('other')
        self.lab.close('other-record', session='other')
        conflict = self.lab.enable(session='other', expect=409)
        self.assertEqual(conflict['error'], 'session_stopped')


class HoldTests(ProjectionCase):
    def test_hold_requires_enabled_and_walked(self):
        self.assertEqual(self.lab.hold('H', 1, expect=404)['error'], 'not_found')
        self.lab.prepare()
        self.lab.enable()
        self.assertEqual(self.lab.hold('H', 1, expect=409)['error'], 'hold_conflict')
        self.assertEqual(self.lab.hold('H', 0, expect=400)['error'], 'invalid_request')
        self.lab.walk()
        self.assertEqual(self.lab.hold('H', 3, expect=409)['error'], 'hold_conflict')

    def test_hold_accept_reclaim_and_conflicts(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        accepted = self.lab.hold('H1', 1)
        self.assertEqual(accepted, {'status': 'accepted', 'request_id': 'H1', 'sequence': 1})
        self.assertEqual(self.lab.hold('H1', 1), accepted)
        self.assertEqual(self.lab.hold('H1', 2, expect=409)['error'], 'hold_conflict')
        conflict = self.lab.hold('H2', 2, expect=409)
        self.assertEqual(conflict['error'], 'hold_conflict')
        self.assertEqual(conflict['hold'], {'request_id': 'H1', 'sequence': 1, 'status': 'accepted'})
        status = self.lab.projection()
        self.assertEqual(status['hold'], {'request_id': 'H1', 'sequence': 1, 'status': 'accepted'})

    def test_hold_request_id_is_unique_across_sessions(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.hold('H1', 1)
        offer = self.lab.offer('O1')['offer']
        self.lab.install(offer)
        for receipt in self.lab.receipts():
            pass
        self.lab.show('S1')
        self.lab.show('S2')
        for receipt in self.lab.receipts():
            self.lab.reconcile(receipt)
        self.lab.close('record')
        self.lab.prepare('second')
        self.lab.enable('second')
        self.lab.walk('second')
        conflict = self.lab.hold('H1', 1, session='second', expect=409)
        self.assertEqual(conflict['error'], 'hold_conflict')

    def test_offer_cutoff_blocks_passed_target(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        offer = self.lab.offer('O1')['offer']
        self.assertEqual(offer['through'], 2)
        conflict = self.lab.hold('H1', 1, expect=409)
        self.assertEqual(conflict['error'], 'hold_conflict')
        self.assertEqual(conflict['through'], 2)
        accepted = self.lab.hold('H2', 2)
        self.assertEqual(accepted['sequence'], 2)


class OfferTests(ProjectionCase):
    def test_offer_pending_until_first_walk(self):
        self.lab.prepare()
        self.lab.enable()
        pending = self.lab.offer('O1', expect=202)
        self.assertEqual(pending, {'status': 'pending'})
        self.lab.walk()
        offer = self.lab.offer('O1')['offer']
        self.assertEqual(offer['through'], 2)
        self.assertEqual(offer['hold_sequence'], None)
        self.assertEqual(offer['policy'], 'offer')
        self.assertEqual(offer['frames'], [{'sequence': 1, 'center': [1, 0]},
                                           {'sequence': 2, 'center': [2, 0]}])
        self.assertEqual(self.lab.offer('O1')['offer'], offer)

    def test_offer_ids_are_unique_across_sessions(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        offer = self.lab.offer('O1')['offer']
        self.lab.install(offer)
        self.lab.show('S1')
        self.lab.reconcile(self.lab.receipts()[0])
        self.lab.close('record')
        self.lab.prepare('second')
        self.lab.enable('second')
        self.lab.walk('second')
        conflict = self.lab.offer('O1', session='second', expect=409)
        self.assertEqual(conflict['error'], 'offer_conflict')

    def test_offer_captures_accepted_hold(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.hold('H1', 1)
        offer = self.lab.offer('O1')['offer']
        self.assertEqual(offer['hold_sequence'], 1)


class ScreenTests(ProjectionCase):
    def test_show_requires_basis_then_holds_first(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.assertEqual(self.lab.show('S1', expect=202), {'status': 'pending'})
        self.lab.hold('H1', 1)
        offer = self.lab.offer('O1')['offer']
        self.lab.install(offer)
        first = self.lab.show('S1')
        self.assertEqual(first['receipt'], {'session': 'tour', 'show_id': 'S1',
                                            'sequence': 1, 'center': [1, 0]})
        second = self.lab.show('S2')
        self.assertEqual(second['receipt']['sequence'], 2)
        self.assertEqual(self.lab.show('S3', expect=202), {'status': 'pending'})
        self.assertEqual([receipt['sequence'] for receipt in self.lab.receipts()], [1, 2])

    def test_show_without_hold_catches_up(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.install(self.lab.offer('O1')['offer'])
        shown = self.lab.show('S1')
        self.assertEqual(shown['receipt']['sequence'], 2)
        self.assertEqual(self.lab.show('S1'), shown)
        self.assertEqual(len(self.lab.receipts()), 1)

    def test_show_id_is_unique_across_sessions(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.install(self.lab.offer('O1')['offer'])
        self.lab.show('S1')
        for receipt in self.lab.receipts():
            self.lab.reconcile(receipt)
        self.lab.close('record')
        self.lab.prepare('second')
        self.lab.enable('second')
        self.lab.walk('second')
        self.lab.install(self.lab.offer('O2', session='second')['offer'], session='second')
        conflict = self.lab.show('S1', session='second', expect=409)
        self.assertEqual(conflict['error'], 'show_conflict')

    def test_install_validation_and_conflicts(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        offer = self.lab.offer('O1')['offer']
        self.assertEqual(self.lab.install(offer, session='other', expect=409)['error'],
                         'install_conflict')
        self.assertEqual(self.lab.install({'offer_id': 'X'}, expect=400)['error'], 'invalid_request')
        self.assertEqual(self.lab.install(offer), {'status': 'installed'})
        self.assertEqual(self.lab.install(offer), {'status': 'installed'})
        changed = {**offer, 'through': 1}
        self.assertEqual(self.lab.install(changed, expect=409)['error'], 'install_conflict')
        other = self.lab.offer('O2')['offer']
        forged = {**other, 'offer_id': 'O2', 'policy': 'show'}
        self.assertEqual(self.lab.install(forged, expect=409)['error'], 'install_conflict')

    def test_late_handover_does_not_regress(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.install(self.lab.offer('O1')['offer'])
        self.assertEqual(self.lab.show('S1')['receipt']['sequence'], 2)
        stale = self.lab.offer('O2')['offer']
        stale = {**stale, 'offer_id': 'O3', 'through': 1,
                 'frames': stale['frames'][:1]}
        self.assertEqual(self.lab.install(stale), {'status': 'installed'})
        self.assertEqual(self.lab.show('S2', expect=202), {'status': 'pending'})
        self.assertEqual([receipt['sequence'] for receipt in self.lab.receipts()], [2])


class ReconcileTests(ProjectionCase):
    def setUp(self):
        super().setUp()
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()

    def test_reconcile_validates_evidence(self):
        self.lab.install(self.lab.offer('O1')['offer'])
        shown = self.lab.show('S1')['receipt']
        self.assertEqual(self.lab.reconcile(shown), {'status': 'recorded'})
        self.assertEqual(self.lab.reconcile(shown), {'status': 'recorded'})
        cross = {**shown, 'session': 'forged'}
        self.assertEqual(self.lab.reconcile(cross, expect=409)['error'], 'reconcile_conflict')
        mismatched = {**shown, 'show_id': 'S9', 'center': [0, 0]}
        self.assertEqual(self.lab.reconcile(mismatched, expect=409)['error'], 'reconcile_conflict')
        unwalked = {**shown, 'show_id': 'S8', 'sequence': 3}
        self.assertEqual(self.lab.reconcile(unwalked, expect=404)['error'], 'not_found')
        rebound = {**shown, 'sequence': 1, 'center': [1, 0]}
        self.assertEqual(self.lab.reconcile(rebound, expect=409)['error'], 'reconcile_conflict')

    def test_reconcile_out_of_order_and_verified(self):
        self.lab.hold('H1', 1)
        self.lab.install(self.lab.offer('O1')['offer'])
        self.lab.show('S1')
        self.lab.show('S2')
        receipts = self.lab.receipts()
        self.lab.reconcile(receipts[1])
        self.assertEqual(self.lab.projection()['verified_sequences'], [2])
        self.lab.reconcile(receipts[0])
        self.assertEqual(self.lab.projection()['verified_sequences'], [1, 2])


class CloseTests(ProjectionCase):
    def test_close_waits_for_complete_evidence(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.hold('H1', 1)
        self.lab.install(self.lab.offer('O1')['offer'])
        self.lab.show('S1')
        self.lab.show('S2')
        receipts = self.lab.receipts()
        self.lab.reconcile(receipts[1])
        self.assertTrue(self.lab.projection()['pending'])
        closing = self.lab.close('record', expect=202)
        self.assertEqual(closing, {'status': 'closing_pending', 'session': 'tour'})
        self.lab.reconcile(receipts[0])
        signed = self.lab.close('record')
        projection = signed['record']['projection']
        self.assertEqual(projection['hold_sequence'], 1)
        self.assertEqual([receipt['sequence'] for receipt in projection['receipts']], [1, 2])
        self.assertFalse(self.lab.projection()['pending'])
        self.assertEqual(self.lab.close('record'), signed)
        self.assertEqual(self.lab.stage_get('/records', receipt_id='record')['record'],
                         signed['record'])

    def test_close_needs_the_screen_for_evidence(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.install(self.lab.offer('O1')['offer'])
        self.lab.show('S1')
        self.lab.reconcile(self.lab.receipts()[0])
        self.lab.stop_screen()
        self.assertEqual(self.lab.close('record', expect=202)['status'], 'closing_pending')
        self.assertTrue(self.lab.projection()['pending'])
        self.lab.start_screen()
        signed = self.lab.close('record')
        self.assertEqual([receipt['sequence'] for receipt in signed['record']['projection']['receipts']],
                         [2])

    def test_close_empty_walk_signs_empty_projection(self):
        self.lab.prepare()
        self.lab.enable()
        signed = self.lab.close('record')
        self.assertEqual(signed['record']['projection'], {'hold_sequence': None, 'receipts': []})
        self.assertEqual(signed['record']['walk'], [])

    def test_normal_session_record_has_no_projection(self):
        self.lab.prepare()
        self.lab.walk()
        signed = self.lab.close('record')
        self.assertNotIn('projection', signed['record'])
        self.assertEqual(self.lab.stage_get('/records', receipt_id='record')['record'],
                         signed['record'])


class RestartTests(ProjectionCase):
    def test_state_survives_restart_and_reclaim(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.hold('H1', 1)
        offer = self.lab.offer('O1')['offer']
        self.lab.install(offer)
        first = self.lab.show('S1')
        self.lab.restart_screen()
        self.lab.restart_stage()
        self.assertEqual(self.lab.offer('O1')['offer'], offer)
        self.assertEqual(self.lab.show('S1'), first)
        second = self.lab.show('S2')
        self.assertEqual(second['receipt']['sequence'], 2)
        for receipt in self.lab.receipts():
            self.lab.reconcile(receipt)
        signed = self.lab.close('record')
        self.lab.restart_stage()
        self.assertEqual(self.lab.stage_get('/records', receipt_id='record')['record'],
                         signed['record'])


class ShowPolicyTests(ProjectionCase):
    policy = 'show'

    def test_hold_redirects_offered_pending_frame(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.install(self.lab.offer('O1')['offer'])
        self.assertEqual(self.lab.hold('H1', 1)['status'], 'accepted')
        redirect = self.lab.offer('O2')['offer']
        self.assertEqual(redirect['hold_sequence'], 1)
        self.lab.install(redirect)
        self.assertEqual(self.lab.show('S1')['receipt']['sequence'], 1)
        self.assertEqual(self.lab.show('S2')['receipt']['sequence'], 2)

    def test_hold_conflicts_after_display_passes_target(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.install(self.lab.offer('O1')['offer'])
        self.assertEqual(self.lab.show('S1')['receipt']['sequence'], 2)
        self.assertEqual(self.lab.hold('H1', 1, expect=409)['error'], 'hold_conflict')

    def test_hold_pending_while_screen_is_down(self):
        self.lab.prepare()
        self.lab.enable()
        self.lab.walk()
        self.lab.install(self.lab.offer('O1')['offer'])
        self.lab.stop_screen()
        self.assertEqual(self.lab.hold('H1', 1, expect=202), {'status': 'pending'})
        status = self.lab.projection()
        self.assertEqual(status['hold'], {'request_id': 'H1', 'sequence': 1, 'status': 'pending'})
        self.assertTrue(status['pending'])
        self.assertEqual(self.lab.hold('H1', 2, expect=409)['error'], 'hold_conflict')
        self.assertEqual(self.lab.hold('H9', 1, expect=409)['error'], 'hold_conflict')
        self.lab.start_screen()
        self.assertEqual(self.lab.hold('H1', 1)['status'], 'accepted')
        self.assertEqual(self.lab.projection()['hold']['status'], 'accepted')


class PlainServiceTests(HttpCase):
    def test_projection_routes_are_not_exposed(self):
        self.lab.prepare()
        self.assertEqual(self.lab.post('/projection', expect=404, session='weekend')['error'],
                         'not_found')
        self.assertEqual(self.lab.get('/projection', expect=404, session='weekend')['error'],
                         'not_found')


if __name__ == '__main__':
    unittest.main()
