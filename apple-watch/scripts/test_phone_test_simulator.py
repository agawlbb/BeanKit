import unittest

from phone_test_simulator import choose


def runtime(version, available=True):
    return {'identifier': 'com.apple.CoreSimulator.SimRuntime.iOS-' + version.replace('.', '-'),
            'version': version, 'name': 'iOS ' + version, 'isAvailable': available}


def phone(identity, state='Shutdown'):
    return {'udid': identity, 'name': 'iPhone test', 'state': state, 'isAvailable': True}


class SimulatorSelectionTests(unittest.TestCase):
    def test_old_first_device_cannot_win_over_compatible_runtime(self):
        old, current = runtime('18.6'), runtime('27.2')
        devices = {old['identifier']: [phone('old')], current['identifier']: [phone('current')]}
        self.assertEqual(choose(devices, [old, current], '27.2')[0]['udid'], 'current')

    def test_unavailable_and_newer_than_sdk_runtimes_are_excluded(self):
        valid, broken, future = runtime('26.2'), runtime('27.2', False), runtime('27.3')
        devices = {r['identifier']: [phone(r['version'])] for r in (valid, broken, future)}
        self.assertEqual(choose(devices, [valid, broken, future], '27.2')[0]['udid'], '26.2')

    def test_booted_compatible_device_can_be_reused(self):
        current = runtime('27.2')
        devices = {current['identifier']: [phone('shutdown'), phone('booted', 'Booted')]}
        self.assertEqual(choose(devices, [current], '27.2')[0]['udid'], 'booted')

    def test_no_compatible_runtime_fails_clearly(self):
        old = runtime('18.6')
        with self.assertRaisesRegex(RuntimeError, 'No available iPhone simulator'):
            choose({old['identifier']: [phone('old')]}, [old], '27.2')


if __name__ == '__main__':
    unittest.main()
