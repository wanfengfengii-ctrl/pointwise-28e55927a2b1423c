import unittest

from tests.support import LINES, live_radio, ok


class OpeningTests(unittest.TestCase):
    def setUp(self):
        self.radio = self.enterContext(live_radio())

    def test_qualified_opening(self):
        opened = self.radio.open_show()
        self.assertEqual(opened['sources'], LINES)
        self.assertEqual(ok(self.radio.bridge('/open')), opened)
        status, pending = self.radio.bridge('/seal', beat=1)
        self.assertEqual((status, pending['error'], pending['roles']),
                         (202, 'pending_audio', ['a', 'b', 'remote']))
        status, absent = self.radio.bridge('/program', 'GET', beat=1)
        self.assertEqual((status, absent['error']), (404, 'missing_program'))

    def test_role_snapshot(self):
        for role in ('b', 'a', 'remote'):
            line = LINES[role]
            self.assertEqual(ok(self.radio.bridge('/patch', line=line, role=role))['role'], role)
        self.assertEqual(self.radio.bridge('/patch', line='extra', role='a')[0], 409)
        self.assertEqual(self.radio.bridge('/patch', line=LINES['a'], role='remote')[0], 409)
        self.assertEqual(self.radio.bridge('/soundcheck', line='alien', samples=[2])[0], 404)
        for role in ('remote', 'b', 'a'):
            ok(self.radio.bridge('/soundcheck', line=LINES[role], samples=[1]))
        opened = ok(self.radio.bridge('/open'))
        self.assertEqual(opened['sources'], LINES)
        self.assertEqual(self.radio.bridge('/patch', line='replacement', role='a')[0], 409)
        self.assertEqual(self.radio.bridge('/soundcheck', line=LINES['a'], samples=[2])[0], 409)
        self.assertEqual(self.radio.bridge('/audio', beat=1, source='other-show', samples=[2])[0], 400)
        actual = ok(self.radio.bridge('/audio', beat=1, source=LINES['a'], samples=[2]))
        self.assertEqual(actual, {'session': self.radio.session, 'beat': 1, 'role': 'a',
                                  'source': LINES['a'], 'samples': [2]})
        sealed_status, pending = self.radio.bridge('/seal', beat=1)
        self.assertEqual((sealed_status, pending['roles']), (202, ['b', 'remote']))

    def test_missing_remote_check(self):
        for role, line in LINES.items():
            ok(self.radio.bridge('/patch', role=role, line=line))
        for role in ('a', 'b'):
            ok(self.radio.bridge('/soundcheck', line=LINES[role], samples=[4]))
        status, pending = self.radio.bridge('/open')
        self.assertEqual((status, pending['error'], pending['roles']), (202, 'pending_open', ['remote']))
        self.assertEqual(self.radio.bridge('/audio', beat=1, source=LINES['a'], samples=[4])[0], 409)
        for invalid in ([], [None], [True], [0.5]):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.radio.bridge('/soundcheck', line=LINES['remote'], samples=invalid)[0], 400)
                status, pending = self.radio.bridge('/open')
                self.assertEqual((status, pending['roles']), (202, ['remote']))
        check = ok(self.radio.bridge('/soundcheck', line=LINES['remote'], samples=[0]))
        self.assertEqual(check['samples'], [0])
        self.assertEqual(ok(self.radio.bridge('/open'))['sources'], LINES)
