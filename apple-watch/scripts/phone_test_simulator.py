"""Choose an installed iPhone runtime supported by the selected SDK and app."""
import json
import subprocess
import sys


def choose(devices, runtimes, sdk):
    maximum = tuple(map(int, sdk.split('.')))
    choices = []
    for runtime in runtimes:
        if not runtime.get('isAvailable') or '.iOS-' not in runtime['identifier']:
            continue
        version = tuple(map(int, runtime['version'].split('.')))
        if not (26,) <= version <= maximum:
            continue
        for device in devices.get(runtime['identifier'], []):
            if (device.get('isAvailable', True) and device['name'].startswith('iPhone')
                    and device['state'] in ('Booted', 'Shutdown')):
                choices.append((version, device['state'] == 'Booted', device['udid'], device, runtime))
    if not choices:
        raise RuntimeError('No available iPhone simulator between iOS 26 and the selected SDK; check installed runtimes on this standard runner')
    _, _, _, device, runtime = max(choices, key=lambda item: item[:3])
    return device, runtime


def main():
    def read(*args):
        return json.loads(subprocess.check_output(['xcrun', 'simctl', 'list', *args, '--json']))
    devices = read('devices', 'available')['devices']
    runtimes = read('runtimes')['runtimes']
    sdk = subprocess.check_output(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-version'], text=True).strip()
    device, runtime = choose(devices, runtimes, sdk)
    print(f"Selected {device['name']} on {runtime['name']} for SDK {sdk}", file=sys.stderr)
    if device['state'] == 'Shutdown':
        subprocess.run(['xcrun', 'simctl', 'boot', device['udid']], check=True, stdout=sys.stderr)
    subprocess.run(['xcrun', 'simctl', 'bootstatus', device['udid'], '-b'], check=True, stdout=sys.stderr)
    print(device['udid'])


if __name__ == '__main__':
    main()
