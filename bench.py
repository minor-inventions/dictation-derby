"""Dictation Derby v1. Only the observer owns the clock and target text."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
MANIFEST = '5c032dd45c2924bd0e92cc6ff283cbd347427ab729439fceea78733a9784d1c3'
QUIET = 0.5
LIMIT = 10


def corpus(root=ROOT):
    data = (root / 'v1.json').read_bytes()
    if hashlib.sha256(data).hexdigest() != MANIFEST:
        raise ValueError('v1 manifest changed')
    rows = json.loads(data)
    for row in rows:
        if hashlib.sha256(clip(row, root).read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('changed audio: ' + row['id'])
    return rows


def clip(row, root=ROOT):
    return root / 'clips' / (row['id'] + '.wav')


def edits(target, text):
    """Exact Unicode Levenshtein distance using Myers' bit-vector algorithm.

    Long dictations need thousands of columns. A Python integer stores the
    vertical cost differences for a whole column, one bit per code point.
    """
    if target == text:
        return 0
    if len(text) < len(target):
        target, text = text, target
    if not target:
        return len(text)
    matches = {}
    for i, char in enumerate(target):
        matches[char] = matches.get(char, 0) | (1 << i)
    distance = len(target)
    last = 1 << (distance - 1)
    positive, negative = -1, 0
    for char in text:
        equal = matches.get(char, 0)
        vertical = equal | negative
        horizontal = (((equal & positive) + positive) ^ positive) | equal
        up = negative | ~(horizontal | positive)
        down = positive & horizontal
        distance += bool(up & last) - bool(down & last)
        up = (up << 1) | 1
        positive = (down << 1) | ~(vertical | up)
        negative = up & vertical
    return distance


class Editor:
    """A fresh document per trial. Live apps type directly into the Tk widget."""
    def __init__(self, window=None):
        self.window = window
        self.value = ''
        if window:
            import tkinter as tk
            self.field = tk.Text(window, width=70, height=12)
            self.field.pack()
            self.field.focus_force()
            window.update()

    def read(self):
        if self.window:
            self.window.update()
            if self.window.focus_displayof() != self.field:
                raise RuntimeError('focus lost')
            return self.field.get('1.0', 'end-1c')
        return self.value

    def close(self):
        if self.window:
            self.field.destroy()


def observe(editor, release, pump, clock=time.monotonic, pause=time.sleep, initial=None):
    changed, last = initial or (release, '')
    while True:
        finished = pump()
        value = editor.read()
        now = clock()
        if now - release > LIMIT:
            return dict(status='timeout')
        if value != last:
            last, changed = value, now
        if finished and last.strip() and now - changed >= QUIET:
            return dict(status='ok', text=last, wait_ms=round((changed-release)*1000, 2))
        pause(.01)


def execute(argv, timeout, tick=None):
    with subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          start_new_session=True) as proc:
        try:
            deadline = time.monotonic() + timeout
            while proc.poll() is None:
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(argv, timeout)
                if tick:
                    tick()
                time.sleep(.01)
            if proc.returncode:
                raise RuntimeError('command failed')
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)


def trial(app, row, window=None):
    editor = Editor(window)
    try:
        if window:
            # Hooks return after dispatching a shortcut. Always attempt release.
            editor.read()
            try:
                execute(app['start'], 5, editor.read)
                time.sleep(.5)
                execute(['/usr/bin/afplay', str(clip(row))], 15, editor.read)
            finally:
                release = time.monotonic()
                # Capture text already present at release and changes during stop.
                snapshots = []
                def capture():
                    window.update()
                    value = editor.field.get('1.0', 'end-1c')
                    if not snapshots or snapshots[-1][1] != value:
                        snapshots.append((time.monotonic(), value))
                execute(app['stop'], 5, capture)
            result = observe(editor, release, lambda: True, initial=snapshots[-1] if snapshots else None)
        else:
            # Atomic document snapshots from an external fixture process.
            import tempfile
            with tempfile.TemporaryDirectory() as folder:
                dest = Path(folder) / 'document'
                release = time.monotonic()
                with subprocess.Popen(app['command'] + [str(clip(row)), str(dest)],
                                      start_new_session=True, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL) as proc:
                    def pump():
                        code = proc.poll()
                        if code:
                            raise RuntimeError('adapter failed')
                        if dest.exists():
                            editor.value = dest.read_bytes().decode()
                        return code == 0
                    try:
                        result = observe(editor, release, pump)
                    finally:
                        if proc.poll() is None:
                            os.killpg(proc.pid, signal.SIGKILL)
        if result['status'] == 'ok':
            result['edits'] = edits(row['target'], result['text'])
        return result
    except subprocess.TimeoutExpired:
        return dict(status='timeout')
    except (RuntimeError, OSError, UnicodeError):
        return dict(status='error')
    finally:
        editor.close()


def summary(rows):
    good = [r for r in rows if r['status'] == 'ok']
    waits = sorted(r['wait_ms'] for r in good)
    return dict(attempts=len(rows), unchanged=sum(r['edits'] == 0 for r in good),
                errors=sum(r['status'] == 'error' for r in rows),
                timeouts=sum(r['status'] == 'timeout' for r in rows),
                edits_on_success=sum(r['edits'] for r in good),
                p50_ms=waits[math.ceil(len(waits)*.5)-1] if waits else None,
                p95_ms=waits[math.ceil(len(waits)*.95)-1] if waits else None,
                wait_minutes_per_100=sum(waits)/len(rows)/600 if rows and len(good) == len(rows) else None)


def compare(apps, window=None):
    rows = corpus()
    reports = [dict(app=a, trials=[]) for a in apps]
    for i, row in enumerate(rows):
        for report in reports[i % len(apps):] + reports[:i % len(apps)]:
            app = report['app']
            if window:
                window.title(app['name'] + ' / ' + row['id'])
            result = trial(app, row, window)
            report['trials'].append(dict(id=row['id'], **result))
            if window and result['status'] != 'ok':
                # Late pastes could contaminate the next app's document.
                return reports
    return reports


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('config', nargs='?', type=Path, default=ROOT / 'demo.json')
    parser.add_argument('--live', action='store_true', help='run trusted Mac shortcut hooks')
    args = parser.parse_args()
    apps = json.loads(args.config.read_text())
    keys = ['start', 'stop'] if args.live else ['command']
    if len(apps) < 2 or len({a['name'] for a in apps}) != len(apps):
        parser.error('provide at least two distinct adapter names')
    for app in apps:
        for key in keys:
            argv = app.get(key)
            if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
                parser.error('missing or invalid ' + key)
    window = None
    if args.live:
        import tkinter as tk
        window = tk.Tk()
        window.attributes('-topmost', True)
    reports = compare(apps, window)
    if window:
        window.destroy()
    for report in reports:
        report['summary'] = summary(report['trials'])
        if len(report["trials"]) != len(corpus()):
            report["summary"]["wait_minutes_per_100"] = None
    print(json.dumps(dict(protocol='v1', manifest=MANIFEST, platform=platform.platform(),
                          mode='live-stop-request' if args.live else 'fixture-launch',
                          reports=reports), indent=2))
    return int(any(r['status'] != 'ok' for a in reports for r in a['trials']))


if __name__ == '__main__':
    sys.exit(main())
