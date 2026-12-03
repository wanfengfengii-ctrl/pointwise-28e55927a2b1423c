import unittest

from tests.support import LINES, live_radio, ok


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.radio = self.enterContext(live_radio())
        self.opened = self.radio.open_show()

    def test_incomplete_beat(self):
        for role in ('a', 'b'):
            ok(self.radio.bridge('/audio', beat=1, source=LINES[role], samples=[4, -2]))
        status, pending = self.radio.bridge('/seal', beat=1)
        self.assertEqual((status, pending['error'], pending['roles']), (202, 'pending_audio', ['remote']))
        status, absent = self.radio.bridge('/program', 'GET', beat=1)
        self.assertEqual((status, absent['error']), (404, 'missing_program'))
        self.assertEqual(self.radio.bridge('/program', 'GET', first=1, last=1)[0], 404)
        ok(self.radio.bridge('/audio', beat=1, source=LINES['remote'], samples=[0, 0]))
        sealed = ok(self.radio.bridge('/seal', beat=1))
        self.assertEqual(sealed['envelope']['tracks']['remote'], [0, 0])
        self.assertEqual(sealed['program']['sound'], [8, -4])
        self.assertEqual(ok(self.radio.bridge('/program', 'GET', beat=1)), sealed['program'])

    def test_immutable_seal(self):
        first = ok(self.radio.bridge('/audio', beat=9, source=LINES['a'], samples=[-2, 3]))
        self.assertEqual(ok(self.radio.bridge('/audio', beat=9, source=LINES['a'], samples=[-2, 3])), first)
        for bad in ([7], [], [True, 2], [-2, None]):
            self.assertEqual(self.radio.bridge('/audio', beat=9, source=LINES['b'], samples=bad)[0], 400)
        self.assertEqual(self.radio.bridge('/audio', beat=9, source=LINES['a'], samples=[5, 3])[0], 409)
        self.assertEqual(self.radio.bridge('/seal', beat=9)[1]['roles'], ['b', 'remote'])
        ok(self.radio.bridge('/audio', beat=9, source=LINES['b'], samples=[1, 4]))
        ok(self.radio.bridge('/audio', beat=9, source=LINES['remote'], samples=[2, -6]))
        sealed = ok(self.radio.bridge('/seal', beat=9))
        self.assertEqual(self.radio.bridge('/audio', beat=9, source=LINES['a'], samples=[99, 3])[0], 409)
        self.assertEqual(ok(self.radio.bridge('/seal', beat=9)), sealed)
        self.assertEqual(sealed['envelope']['tracks']['a'], [-2, 3])
        self.assertEqual(sealed['program']['sound'], [1, 1])
        self.assertEqual(sealed['program']['open_id'], self.opened['open_id'])
        self.assertEqual(sealed['program']['seal_id'], sealed['envelope']['seal_id'])

    def test_equal_samples_from_distinct_inputs(self):
        sealed = self.radio.finish_beat(1, [4], [4], [4])
        program = ok(self.radio.bridge('/program', 'GET', beat=1))
        self.assertEqual(program['sound'], [12])
        self.assertEqual(program['sources'], LINES)
        self.assertEqual((program['session'], program['beat']), (self.radio.session, 1))
        self.assertEqual(sealed['envelope']['tracks'], {'a': [4], 'b': [4], 'remote': [4]})

    def test_signed_vectors(self):
        self.radio.finish_beat(2, [4, -5, 0], [4, 1, 0], [4, 0, -3])
        program = ok(self.radio.bridge('/program', 'GET', first=2, last=2))
        self.assertEqual(program['beats'][0]['sound'], [12, -4, -3])
        self.assertEqual(program['beats'][0]['sources'], LINES)
