import unittest
from copy import deepcopy

from tests.support import live_radio, ok


def conflicting_document(sealed):
    different = deepcopy(sealed)
    document = different['envelope']
    document['tracks']['remote'][0] += 2
    document['program'][0] += 2
    return different


class ReceivingTests(unittest.TestCase):
    def setUp(self):
        self.radio = self.enterContext(live_radio())
        self.radio.open_show()

    def test_conflicting_copy(self):
        sealed = self.radio.finish_beat(1, [4], [3], [5])
        original = ok(self.radio.receive(sealed))
        self.assertEqual(original['seal_id'], sealed['program']['seal_id'])
        self.assertEqual(ok(self.radio.receive(sealed)), original)
        status, conflict = self.radio.receive(conflicting_document(sealed))
        self.assertEqual((status, conflict['error']), (409, 'copy_conflict'))
        self.assertEqual(ok(self.radio.receive(sealed)), original)
        self.radio.stop_bridge()
        ok(self.radio.site('/partition', state='open'))
        played = ok(self.radio.site('/play', beat=1, request_id='original'))
        self.assertEqual((played['sound'], played['seal_id']), ([5], original['seal_id']))

    def test_reopen_copy(self):
        sealed = self.radio.finish_beat(1, [4], [3], [5])
        self.assertEqual(self.radio.site('/partition', state='open')[0], 404)
        original = ok(self.radio.receive(sealed))
        self.assertEqual(self.radio.site('/partition', state='ajar')[0], 400)
        ok(self.radio.site('/partition', state='open'))
        self.radio.stop_bridge()
        self.radio.reopen_site()
        self.assertEqual(ok(self.radio.receive(sealed)), original)
        self.assertEqual(self.radio.receive(conflicting_document(sealed))[0], 409)
        played = ok(self.radio.site('/play', beat=1, request_id='after-reopen'))
        self.assertEqual((played['partition'], played['sound']), ('open', [5]))
        self.assertEqual(ok(self.radio.site('/receipt', 'GET', request_id='after-reopen')), played)

    def test_retry_after_conflict(self):
        ok(self.radio.receive(self.radio.finish_beat(1, [4], [4], [4])))
        status, pending = self.radio.site('/play', beat=2, request_id='later')
        self.assertEqual((status, pending['error']), (202, 'pending_copy'))
        self.assertEqual(self.radio.site('/receipt', 'GET', request_id='later')[0], 404)
        second = self.radio.finish_beat(2, [4], [3], [5])
        ok(self.radio.receive(second))
        self.assertEqual(self.radio.receive(conflicting_document(second))[0], 409)
        self.radio.stop_bridge()
        ok(self.radio.site('/partition', state='open'))
        played = ok(self.radio.site('/play', beat=2, request_id='later'))
        self.assertEqual((played['sound'], played['sequence']), ([5], 1))
        self.assertEqual(ok(self.radio.site('/play', beat=2, request_id='later')), played)
        self.assertEqual(ok(self.radio.site('/play', beat=1, request_id='next'))['sequence'], 2)

    def test_invalid_copy_has_no_local_effect(self):
        sealed = self.radio.finish_beat(1, [4], [3], [5])
        envelope = sealed['envelope']
        self.assertEqual(self.radio.site('/receive', beat=2, envelope=envelope)[0], 400)
        no_remote = deepcopy(envelope)
        del no_remote['tracks']['remote']
        self.assertEqual(self.radio.site('/receive', beat=1, envelope=no_remote)[0], 400)
        self.assertEqual(self.radio.site('/partition', state='open')[0], 404)
        status, pending = self.radio.site('/play', beat=1, request_id='after-valid-copy')
        self.assertEqual((status, pending['error']), (202, 'pending_copy'))
        ok(self.radio.receive(sealed))
        played = ok(self.radio.site('/play', beat=1, request_id='after-valid-copy'))
        self.assertEqual((played['partition'], played['sound'], played['sequence']), ('closed', [8], 1))
