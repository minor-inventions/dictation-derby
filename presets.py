"""Local app discovery and guided native runner configuration."""
from pathlib import Path
import platform
import plistlib
import re

# Suggested test bindings only. Never read or modify a product's preferences.
# id: display name, bundle filename, processing, gesture, shortcut
PRESETS = {
    'morse': ('Morse', 'Morse.app', 'local', 'hold', 'option+space'),
    'morse-dev': ('Morse Dev', 'Morse Dev.app', 'local', 'hold', 'option+space'),
    'wispr-flow': ('Wispr Flow', 'Wispr Flow.app', 'cloud', 'hold', 'control+option+space'),
    'superwhisper': ('Superwhisper', 'superwhisper.app', None, 'toggle', 'option+shift+space'),
    'apple-dictation': ('Apple Dictation', None, None, 'toggle', 'control+option+shift+space'),
}


def discover(roots=None):
    """Look only at known bundles. No launch, accessibility or preference access."""
    if roots is None:
        roots = (Path('/Applications'), Path.home() / 'Applications')
    found = {}
    for key, (_, bundle, *_) in PRESETS.items():
        if bundle is None:
            if platform.mac_ver()[0]:
                found[key] = 'macOS ' + platform.mac_ver()[0]
            continue
        for root in roots:
            try:
                with (root / bundle / 'Contents/Info.plist').open('rb') as f:
                    info = plistlib.load(f)
            except (OSError, plistlib.InvalidFileException, ValueError):
                continue
            if not isinstance(info, dict):
                continue
            version = info.get('CFBundleShortVersionString') or info.get('CFBundleVersion')
            build = info.get('CFBundleVersion')
            if isinstance(version, str) and version.strip() and version.isprintable():
                if isinstance(build, str) and build and build != version and build.isprintable():
                    version += f' ({build})'
                found[key] = version
                break
    return found


def show_presets(found):
    print('App IDs            Installed version       Suggested binding')
    for key, (_, _, _, gesture, keys) in PRESETS.items():
        print(f"{key:18} {found.get(key, 'not detected'):23} {gesture} {keys}")


def shortcut(text, gesture):
    keys = text.lower().split('+')
    if text in ('left-option', 'right-option') and gesture == 'hold':
        return (58 if text == 'left-option' else 61), []
    mods = set(keys[:-1])
    if (keys[-1] != 'space' or not mods.intersection({'control', 'option'})
            or not mods <= {'control', 'option', 'shift', 'command'} or len(mods) != len(keys) - 1):
        raise ValueError('Use option or control plus space, optionally shift or command. '
                         'Hold also supports left-option and right-option.')
    return 49, sorted(mods)


def binding(app):
    keys = {58: 'left-option', 61: 'right-option'}.get(app['keyCode'])
    return keys or '+'.join(sorted(app['modifiers']) + ['space'])


def identifiers(text):
    ids = [key.strip().lower() for key in text.split(',')]
    if len(set(ids)) != len(ids) or not all(re.fullmatch('[a-z0-9]+(-[a-z0-9]+)*', k) for k in ids):
        raise ValueError('Use distinct comma-separated app IDs, for example morse,wispr-flow.')
    return ids


def ask(label, default=None, choices=None):
    while True:
        answer = input(label + (f' [{default}]' if default else '') + ' > ').strip() or default
        if answer and answer.isprintable() and (not choices or answer in choices):
            return answer
        print('Choose ' + ', '.join(choices) if choices else 'Enter a value.')


def wizard(selection, found):
    show_presets(found)
    print('\nUse an unlisted ID for another app. Accept a suggestion with Return.')
    print('Match each binding in the app first. Derby cannot change or verify its settings.')
    ids = identifiers(selection or ask('App IDs, separated by commas'))
    apps = []
    used = set()
    for key in ids:
        name, _, processing, gesture, hotkey = PRESETS.get(key, (None, None, None, 'hold', None))
        print(f'\n{key}')
        if name is None:
            name = ask('App name')
        version = ask('Version', found.get(key))
        processing = ask('Processing (local/cloud/hybrid/unknown)', processing,
                         ('local', 'cloud', 'hybrid', 'unknown'))
        gesture = ask('Gesture (hold/toggle)', gesture, ('hold', 'toggle'))
        while True:
            keys = ask('Shortcut, e.g. option+space', hotkey).lower()
            try:
                code, modifiers = shortcut(keys, gesture)
                signature = (code, tuple(modifiers))
                if signature in used:
                    raise ValueError('Another selected app already uses this shortcut.')
                used.add(signature)
                break
            except ValueError as exc:
                print(exc)
                hotkey = None
        app = dict(id=key, name=name, version=version, processing=processing, gesture=gesture,
                   keyCode=code, modifiers=modifiers)
        if key in found:
            app['detectedVersion'] = found[key]
        apps.append(app)
    return apps


def app_id(app):
    return app.get('id', re.sub('[^a-z0-9]+', '-', app['name'].lower()).strip('-'))


def select(apps, selection=None):
    if not isinstance(apps, list) or not apps:
        raise ValueError('Expected a nonempty app list. Run ./derby setup.')
    index = {}
    for app in apps:
        if not isinstance(app, dict) or not isinstance(app.get('name'), str):
            raise ValueError('Invalid app entry. Run ./derby setup.')
        key = app_id(app)
        if not isinstance(key, str) or not key or key in index:
            raise ValueError('App IDs must be distinct. Run ./derby setup.')
        index[key] = app
    ids = identifiers(selection) if selection is not None else list(index)
    for key in ids:
        if key not in index:
            raise ValueError(f'{key} is not configured. Saved IDs: ' + ', '.join(index))
    return [index[key] for key in ids]


def check_versions(apps, found):
    for app in apps:
        if 'detectedVersion' in app and (not app.get('detectedVersion') or
                                         found.get(app.get('id')) != app['detectedVersion']):
            raise ValueError(f"{app['name']} changed or moved. Run ./derby setup to confirm its version.")
