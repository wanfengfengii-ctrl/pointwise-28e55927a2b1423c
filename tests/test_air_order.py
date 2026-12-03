"""Tests for the shift handover air-order cross-check (AIR_ORDER.md).

Covers registration contracts, the connected P/C order verdicts (including the
held-reply inversion), 202 progress, 404/400/409 errors, explicit offline
partitioned timelines that must sign unknown, persistence/reopen/idempotent
reclaim, and a concurrent smoke run.  The original regression suite lives in
the other tests/test_*.py modules and is run by check_project.py.
"""

import unittest
from concurrent.futures import ThreadPoolExecutor

from airorder.ledger import verify_chain_for_order
from tests.air_order_example import PLAY, CUE, inverted_replies, prepare
from tests.support import live_radio, ok


SESSION = 'shift'
ORDER_ID = 'order-1'
REG = {
    'order_id': ORDER_ID,
    'play_beat': 1,
    'play_request_id': 'listen',
    'program_beat': 2,
}


def register_both(radio, reg=None):
    reg = dict(REG if reg is None else reg)
    body = {'session': radio.session, **reg}
    for call in (radio.bridge, radio.site):
        status, reply = call('/air-order/register', **body)
        assert status == 200, f'registration failed: {status} {reply}'
        assert reply == body, f'registration echo mismatch: {reply!r} != {body!r}'
    return body


def review_post(radio, order_id=ORDER_ID):
    return radio.site('/air-order', 'POST', order_id=order_id)


def review_get(radio, order_id=ORDER_ID):
    return radio.site('/air-order', 'GET', order_id=order_id)


def assert_evidence_chains(testcase, body):
    evidence = body['evidence']
    testcase.assertIsNotNone(evidence)
    testcase.assertTrue(verify_chain_for_order(
        ORDER_ID, evidence['ledgers']['site']['events']))
    testcase.assertTrue(verify_chain_for_order(
        ORDER_ID, evidence['ledgers']['bridge']['events']))
    testcase.assertTrue(evidence['proofs'])
    paths = {proof['path'] for proof in evidence['proofs']}
    return evidence, paths


class RegistrationContractTests(unittest.TestCase):
    def setUp(self):
        self.radio = self.enterContext(live_radio(SESSION))

    def test_register_echo_reclaim_and_binding_conflicts(self):
        body = register_both(self.radio)
        for call in (self.radio.bridge, self.radio.site):
            status, reply = call('/air-order/register', **body)
            self.assertEqual((status, reply), (200, body))

        # Same order id rebound to different parameters -> 409 on each end.
        rebound = {'session': SESSION, 'order_id': ORDER_ID, 'play_beat': 1,
                   'play_request_id': 'other-request', 'program_beat': 3}
        self.assertEqual(self.radio.bridge('/air-order/register', **rebound)[0], 409)
        self.assertEqual(self.radio.site('/air-order/register', **rebound)[0], 409)

        # Same session with a different order id -> 409 (one pair per session).
        other_order = {'session': SESSION, 'order_id': 'order-2', 'play_beat': 1,
                       'play_request_id': 'listen', 'program_beat': 2}
        self.assertEqual(self.radio.bridge('/air-order/register', **other_order)[0], 409)
        self.assertEqual(self.radio.site('/air-order/register', **other_order)[0], 409)

        # The original document can still be re-claimed after the conflicts.
        for call in (self.radio.bridge, self.radio.site):
            status, reply = call('/air-order/register', **body)
            self.assertEqual((status, reply), (200, body))

    def test_registration_field_errors_return_400(self):
        register_both(self.radio)
        bad_documents = [
            {'session': SESSION, 'order_id': 'o', 'play_beat': 1, 'play_request_id': 'l'},
            {'session': SESSION, 'order_id': 'o', 'play_beat': 1, 'play_request_id': 'l',
             'program_beat': 2, 'extra': 1},
            {'session': SESSION, 'order_id': 'o', 'play_beat': 2, 'play_request_id': 'l',
             'program_beat': 2},
            {'session': SESSION, 'order_id': 'o', 'play_beat': 0, 'play_request_id': 'l',
             'program_beat': 2},
            {'session': SESSION, 'order_id': 'o', 'play_beat': -1, 'play_request_id': 'l',
             'program_beat': 2},
            {'session': SESSION, 'order_id': 'o', 'play_beat': 1.5, 'play_request_id': 'l',
             'program_beat': 2},
            {'session': SESSION, 'order_id': 'o', 'play_beat': True, 'play_request_id': 'l',
             'program_beat': 2},
            {'session': SESSION, 'order_id': 'o ', 'play_beat': 1, 'play_request_id': 'l',
             'program_beat': 2},
            {'session': SESSION, 'order_id': 'o', 'play_beat': 1, 'play_request_id': '',
             'program_beat': 2},
            {'session': '', 'order_id': 'o', 'play_beat': 1, 'play_request_id': 'l',
             'program_beat': 2},
        ]
        for doc in bad_documents:
            status, reply = self.radio.site('/air-order/register', **doc)
            self.assertEqual(status, 400, f'expected 400 for {doc!r}, got {status} {reply}')

    def test_review_unknown_order_and_field_errors(self):
        status, reply = review_post(self.radio, 'never-registered')
        self.assertEqual((status, reply['error']), (404, 'unknown_air_order'))
        status, reply = review_get(self.radio, 'never-registered')
        self.assertEqual((status, reply['error']), (404, 'unknown_air_order'))

        status, reply = self.radio.site('/air-order', 'POST')
        self.assertEqual(status, 400)
        status, reply = self.radio.site('/air-order', 'POST', order_id=ORDER_ID, extra='x')
        self.assertEqual(status, 400)
        status, reply = self.radio.site('/air-order', 'GET', order_id='')
        self.assertEqual(status, 400)

    def test_cross_end_registration_mismatch_is_409(self):
        site_doc = {'session': SESSION, **REG}
        self.assertEqual(ok(self.radio.site('/air-order/register', **site_doc))['order_id'],
                         ORDER_ID)
        bridge_doc = {'session': SESSION, 'order_id': ORDER_ID, 'play_beat': 1,
                      'play_request_id': 'listen', 'program_beat': 9}
        self.assertEqual(ok(self.radio.bridge('/air-order/register', **bridge_doc))['program_beat'], 9)
        status, reply = review_post(self.radio)
        self.assertEqual((status, reply['error']), (409, 'air_order_mismatch'))
        status, reply = review_get(self.radio)
        self.assertEqual((status, reply['error']), (409, 'air_order_mismatch'))


class ConnectedOrderTests(unittest.TestCase):
    def test_play_first_despite_inverted_reply(self):
        with live_radio(SESSION) as radio:
            register_both(radio)
            prepare(radio)
            play, seal = inverted_replies(radio)

            status, body = review_post(radio)
            self.assertEqual(status, 200, body)
            self.assertEqual(set(body), {'session', 'order_id', 'relation', 'play', 'program', 'evidence'})
            self.assertEqual(body['session'], SESSION)
            self.assertEqual(body['order_id'], ORDER_ID)
            self.assertEqual(body['relation'], 'play_first')
            self.assertEqual(body['play'], {
                'beat': 1, 'request_id': 'listen',
                'sequence': play['sequence'], 'seal_id': play['seal_id'],
            })
            self.assertEqual(body['play']['sequence'], 1)
            self.assertEqual(body['program'], {
                'beat': 2, 'open_id': seal['program']['open_id'],
                'seal_id': seal['program']['seal_id'],
            })
            self.assertEqual(play['sound'], [5])
            self.assertEqual(seal['program']['sound'], [12])

            _evidence, paths = assert_evidence_chains(self, body)
            self.assertIn('play_attest_observed_by_program_commit', paths)
            self.assertNotIn('program_attest_observed_by_play_commit', paths)
            self.assertNotIn('play_pre_commit_preview_observed_program', paths)

            # GET reads the signed result; POST is idempotent on the same number.
            get_status, get_body = review_get(radio)
            self.assertEqual((get_status, get_body), (200, body))
            self.assertEqual(ok(review_post(radio)), body)

    def test_program_first_when_c_seals_before_p(self):
        with live_radio(SESSION) as radio:
            register_both(radio)
            prepare(radio)

            seal = ok(radio.bridge('/seal', **CUE))
            play = ok(radio.site('/play', **PLAY))
            self.assertEqual((play['sound'], play['sequence'], play['partition']), ([5], 1, 'open'))
            self.assertEqual(seal['program']['sound'], [12])

            status, body = review_post(radio)
            self.assertEqual(status, 200, body)
            self.assertEqual(body['relation'], 'program_first')
            self.assertEqual(body['play'], {
                'beat': 1, 'request_id': 'listen', 'sequence': 1,
                'seal_id': play['seal_id'],
            })
            self.assertEqual(body['program'], {
                'beat': 2, 'open_id': seal['program']['open_id'],
                'seal_id': seal['program']['seal_id'],
            })
            _evidence, paths = assert_evidence_chains(self, body)
            self.assertTrue(
                {'program_attest_observed_by_play_commit',
                 'play_pre_commit_preview_observed_program'} & paths,
                paths,
            )
            self.assertNotIn('play_attest_observed_by_program_commit', paths)

    def test_review_returns_202_until_both_originals_exist(self):
        with live_radio(SESSION) as radio:
            register_both(radio)
            prepare(radio)

            status, body = review_post(radio)
            self.assertEqual(status, 202)
            self.assertEqual(body['error'], 'air_order_pending')
            self.assertEqual(body['reason'], 'missing_play')

            status, body = review_get(radio)
            self.assertEqual(status, 202)
            self.assertEqual(body['error'], 'air_order_pending')

            play = ok(radio.site('/play', **PLAY))
            status, body = review_post(radio)
            self.assertEqual((status, body['reason']), (202, 'missing_program'))

            seal = ok(radio.bridge('/seal', **CUE))
            status, signed = review_post(radio)
            self.assertEqual(status, 200, signed)
            self.assertEqual(signed['relation'], 'play_first')
            self.assertEqual(signed['play']['seal_id'], play['seal_id'])
            self.assertEqual(signed['program']['seal_id'], seal['program']['seal_id'])

            # The unsigned GET earlier never created a decision; now GET reads it.
            self.assertEqual(review_get(radio)[1], signed)

    def test_review_202_when_bridge_evidence_unreachable_then_recovers(self):
        with live_radio(SESSION) as radio:
            register_both(radio)
            prepare(radio)
            ok(radio.site('/play', **PLAY))
            ok(radio.bridge('/seal', **CUE))

            radio.stop_bridge()
            status, body = review_post(radio)
            self.assertEqual((status, body['reason']), (202, 'bridge_unavailable'))
            self.assertEqual(review_post(radio)[0], 202)  # nothing signed yet

            radio.start_bridge()
            status, body = review_post(radio)
            self.assertEqual(status, 200, body)
            self.assertEqual(body['relation'], 'play_first')

    def test_registered_request_wrong_beat_is_409_other_plays_continue(self):
        with live_radio(SESSION) as radio:
            register_both(radio)
            prepare(radio)

            status, body = radio.site('/play', beat=2, request_id='listen')
            self.assertEqual((status, body['error']), (409, 'play_conflict'))

            status, body = radio.site('/play', beat=1, request_id='listen', offline='true')
            self.assertEqual(status, 400)
            status, body = radio.site('/play', beat=1, request_id='listen', offline=1)
            self.assertEqual(status, 400)

            play = ok(radio.site('/play', **PLAY))
            self.assertEqual((play['sound'], play['sequence']), ([5], 1))

            # Another request on the designated beat is an ordinary playback.
            other = ok(radio.site('/play', beat=1, request_id='room-other'))
            self.assertEqual((other['sound'], other['sequence']), ([5], 2))

            # The registered request still re-claims its original receipt.
            self.assertEqual(ok(radio.site('/play', **PLAY)), play)


class ActionMismatchTests(unittest.TestCase):
    def test_play_action_surfaces_verified_cross_end_mismatch_409(self):
        with live_radio(SESSION) as radio:
            # The two ends were handed different bindings for the same order id.
            ok(radio.site('/air-order/register', session=SESSION, **REG))
            bridge_conflict = {'session': SESSION, 'order_id': ORDER_ID, 'play_beat': 1,
                               'play_request_id': 'listen', 'program_beat': 9}
            ok(radio.bridge('/air-order/register', **bridge_conflict))
            prepare(radio)

            status, body = radio.site('/play', beat=1, request_id='listen')
            self.assertEqual((status, body.get('error')), (409, 'air_order_mismatch'), body)
            # The review verifies the same binding conflict and refuses to sign.
            self.assertEqual(review_post(radio)[0], 409)

    def test_seal_action_surfaces_verified_cross_end_mismatch_409(self):
        with live_radio(SESSION) as radio:
            ok(radio.bridge('/air-order/register', session=SESSION, **REG))
            site_conflict = {'session': SESSION, 'order_id': ORDER_ID, 'play_beat': 1,
                             'play_request_id': 'listen', 'program_beat': 9}
            ok(radio.site('/air-order/register', **site_conflict))
            prepare(radio)

            status, body = radio.bridge('/seal', beat=2)
            self.assertEqual((status, body.get('error')), (409, 'air_order_mismatch'), body)
            self.assertEqual(review_post(radio)[0], 409)


class OfflinePartitionTests(unittest.TestCase):
    def _offline_timeline(self, radio, play_first):
        register_both(radio)
        prepare(radio)
        if play_first:
            radio.stop_bridge()
            play = ok(radio.site('/play', beat=1, request_id='listen', offline=True))
            radio.stop_site()
            radio.start_bridge()
            seal = ok(radio.bridge('/seal', beat=2, offline=True))
            radio.start_site()
        else:
            radio.stop_site()
            seal = ok(radio.bridge('/seal', beat=2, offline=True))
            radio.stop_bridge()
            radio.start_site()
            play = ok(radio.site('/play', beat=1, request_id='listen', offline=True))
            radio.start_bridge()
        self.assertEqual((play['sound'], play['sequence']), ([5], 1))
        self.assertEqual(seal['program']['sound'], [12])
        status, body = review_post(radio)
        self.assertEqual(status, 200, body)
        self.assertEqual(body['relation'], 'unknown')
        self.assertIsNone(body['evidence'])
        self.assertEqual(body['play'], {
            'beat': 1, 'request_id': 'listen', 'sequence': 1, 'seal_id': play['seal_id']})
        self.assertEqual(body['program'], {
            'beat': 2, 'open_id': seal['program']['open_id'], 'seal_id': seal['program']['seal_id']})
        # The unknown verdict is durable and readable by number.
        self.assertEqual(review_get(radio)[1], body)
        self.assertEqual(review_post(radio)[1], body)
        return body

    def test_offline_play_first_partition_signs_unknown(self):
        with live_radio(SESSION) as radio:
            self._offline_timeline(radio, True)

    def test_offline_program_first_partition_signs_unknown(self):
        with live_radio(SESSION) as radio:
            self._offline_timeline(radio, False)


class PersistenceAndConcurrencyTests(unittest.TestCase):
    def test_signed_result_survives_reopen_and_late_replay(self):
        with live_radio(SESSION) as radio:
            register_both(radio)
            prepare(radio)
            play, seal = inverted_replies(radio)

            status, signed = review_post(radio)
            self.assertEqual(status, 200, signed)
            self.assertEqual(signed['relation'], 'play_first')

            # Same-parameter re-submissions reclaim the exact originals and
            # re-deliver attestations idempotently (late messages).
            self.assertEqual(ok(radio.site('/play', **PLAY)), play)
            self.assertEqual(ok(radio.bridge('/seal', **CUE)), seal)

            # Reopen both stores from their original SQLite files.
            radio.reopen_site()
            radio.stop_bridge()
            radio.start_bridge()

            self.assertEqual(review_get(radio)[1], signed)
            self.assertEqual(review_post(radio)[1], signed)

            # Originals are still the same after reopening.
            self.assertEqual(ok(radio.site('/receipt', 'GET', request_id='listen')), play)
            self.assertEqual(ok(radio.bridge('/seal', **CUE)), seal)
            self.assertEqual(review_post(radio)[1], signed)

    def test_concurrent_actions_complete_and_review_is_consistent(self):
        with live_radio(SESSION) as radio:
            register_both(radio)
            prepare(radio)
            with ThreadPoolExecutor(max_workers=2) as pool:
                play_future = pool.submit(radio.site, '/play', **PLAY)
                seal_future = pool.submit(radio.bridge, '/seal', **CUE)
                play_reply = play_future.result(timeout=30)
                seal_reply = seal_future.result(timeout=30)
            self.assertEqual(play_reply[0], 200, play_reply)
            self.assertEqual(seal_reply[0], 200, seal_reply)

            status, body = review_post(radio)
            self.assertEqual(status, 200, body)
            self.assertIn(body['relation'],
                          ('play_first', 'program_first', 'unknown'))
            if body['relation'] == 'unknown':
                self.assertIsNone(body['evidence'])
            else:
                _evidence, paths = assert_evidence_chains(self, body)
                self.assertTrue(paths)

    def test_unregistered_session_still_uses_original_flow(self):
        with live_radio('morning') as radio:
            radio.open_show()
            sealed = radio.finish_beat(1, [4], [4], [4])
            ok(radio.receive(sealed))
            ok(radio.site('/partition', state='open'))
            # Optional offline is accepted but there is no order to bind it to.
            receipt = ok(radio.site('/play', beat=1, request_id='ordinary', offline=True))
            self.assertEqual(receipt['sound'], [4])
            # The ordinary review pipeline is untouched.
            report = ok(radio.site('/close', first=1, last=1, report_id='ordinary'))
            self.assertEqual([item['beat'] for item in report['program']], [1])


if __name__ == '__main__':
    unittest.main()
