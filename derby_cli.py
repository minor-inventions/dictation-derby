"""Set up, calibrate and compare Mac dictation apps."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

import details
import diagnostics
import presets
import reports
import study
import suite

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / 'results'
CONFIG = RESULTS / 'apps.json'
EXAMPLE = ROOT / 'native.example.json'


def build():
    if platform.system() != 'Darwin' or int(platform.mac_ver()[0].split('.')[0] or 0) < 14:
        raise ValueError('Native runs need macOS 14+ and Swift 5.9+. Try ./derby demo anywhere.')
    try:
        subprocess.run(['swift', 'build', '-c', 'release'], cwd=ROOT, stdout=sys.stderr, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError('Build failed. Check Xcode Command Line Tools and swift --version.') from exc
    return ROOT / '.build/release/derby-mac'


def native(binary, mode, apps=None):
    args = [binary, mode]
    payload = None
    if apps is not None:
        args.append('-')
        payload = json.dumps(apps, allow_nan=False).encode()
    # Keep the native window in control of releasing any active shortcut.
    live = mode in ('--calibrate', '--guided-live', '--guided-suite')
    with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          start_new_session=live) as proc:
        try:
            output, _ = proc.communicate(payload)
        except KeyboardInterrupt:
            if not live:
                raise
            print('Use End run in the Derby window to release the shortcut.', file=sys.stderr)
            output, _ = proc.communicate()
    if proc.returncode not in (0, 1) or (proc.returncode and not live):
        raise ValueError('Native check failed. Verify the configuration and run ./derby doctor.')
    return proc.returncode, output


def load_apps(path, selection):
    if not path.is_file():
        raise ValueError(f'No configuration at {path}. Run ./derby setup first.')
    return presets.select(reports.loads(path.read_bytes()), selection)


def describe(apps):
    for app in apps:
        print(f"{app['name']}  {app['version']}  ·  {app['processing']}  ·  "
              f"{app['gesture']} {presets.binding(app)}", flush=True)


def doctor(binary, path):
    found = presets.discover()
    presets.show_presets(found)
    checks = reports.loads(native(binary, '--doctor')[1])
    print('\nOK   Native runner and verified audio')
    for key, label, fix in [
        ('loopback', 'Virtual input and output match',
         'Select the same virtual loopback for Sound input and output, then in each app.'),
        ('posting', 'Shortcut posting allowed',
         'Check Privacy & Security → Accessibility for the invoking app or runner, then reopen it.'),
    ]:
        print('OK   ' + label if checks[key] else 'FIX  ' + fix)
    if path is None and not CONFIG.exists():
        print('NEXT Run ./derby setup to choose apps and shortcuts.')
        return 1
    apps = load_apps(path or CONFIG, None)
    native(binary, '--check', apps)
    presets.check_versions(apps, found)
    print('OK   Configured bindings are valid and distinct')
    describe(apps)
    print('Check all bindings against app and system shortcuts before calibration.')
    if not all(checks.values()):
        return 1
    print('NEXT Run ./derby calibrate to verify the actual apps and their inputs.')
    return 0


def setup(binary, args):
    path = args.config or CONFIG
    if path.is_symlink():
        raise ValueError('Choose a regular configuration file.')
    replacing = path.exists()
    apps = presets.wizard(args.apps, presets.discover())
    native(binary, '--check', apps)
    print('\nCheck your app settings against this list.')
    describe(apps)
    prompt = ('Replace ' if replacing else 'Save ') + str(path) + '? [y/N] '
    if input(prompt).strip().lower() not in ('y', 'yes'):
        print('Cancelled. No configuration saved.')
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w')
    temp = Path(f.name)
    try:
        with f:
            json.dump(apps, f, indent=2)
            f.write('\n')
        if replacing:
            temp.replace(path)
        else:
            os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    print('Saved. Check routing and permissions with ./derby doctor.')
    return 0


def summarize(raw, as_json=False, version=diagnostics.VERSION, human_dir=None):
    data = reports.loads(raw)
    scorer = details if isinstance(data, dict) and data.get('protocol') == 'detail-v1' else diagnostics
    if suite.extended(data) or (isinstance(data, dict) and 'judgment_seed' in data):
        scores = study.diagnose(raw, human_dir, version)
    elif human_dir is not None:
        raise ValueError('--human-dir only applies to human-v1.')
    else:
        scores = scorer.diagnose(raw, version)
    if as_json:
        print(json.dumps(scores, indent=2, allow_nan=False))
    else:
        mode = scores['mode']
        print(f"{scores['protocol']} · {mode} · {scores['diagnostics']}")
        if mode in ('fixture-launch', 'native-simulation'):
            print('Scripted checks only. No product measurements.')
        if 'repeats' in scores:
            print(f"{scores['repeats']} round(s) · manifest {scores['manifest'][:12]}")
        if 'warmup' in scores:
            print('One unscored calibration per app.')
        if not scores['complete']:
            print('Incomplete run. Inspect failures before comparing.')
        for entry in scores['reports']:
            s = entry['summary']
            label = ''.join(c if c.isprintable() else '?' for c in entry['app']['name'])
            print(f"\n{label}  ·  {s['successes']}/{s['planned']} successful  ·  "
                  f"{s['exact']}/{s['attempts']} exact")
            if s['successes']:
                wer = s['wer_on_success']
                rate = f'{wer:.1%}' if wer is not None else 'undefined'
                print(f"  {s['character_edits_on_success']} character edits  ·  "
                      f"{rate} word error rate on successes")
            if s.get('critical_details'):
                c = s['critical_details']
                print(f"  Details  {c.get('match', 0)} matched  ·  {c.get('mismatch', 0)} wrong"
                      f"  ·  {c.get('review', 0)} need review")
            if 'consistency' in s:
                c = s['consistency']
                print(f"  Output changed across rounds on {c['changed_clips']}/{c['complete_clips']} complete clips")
            if 'wait_and_edit_minutes_per_100' in s:
                print(f"  Wait and edit  {s['wait_and_edit_minutes_per_100']:.2f} minutes per 100 takes")
            if 'judgments' in s:
                j = s['judgments']
                print(f"  Reviewer  {j['sendable']} sendable  ·  {j['edit']} edit  ·  {j['critical']} critical")
            if 'pairs_matched' in s:
                print(f"  {s['pairs_matched']}/{s['pairs_planned']} pairs matched")
            if s['successes'] < s['planned']:
                print(f"  {s['errors']} errors  ·  {s['timeouts']} timeouts  ·  "
                      f"{s['unattempted']} unattempted")
            for field, title in [('first_ms', 'First text'), ('wait_ms', 'Final text')]:
                times = sorted(row[field] for row in entry['trials'] if field in row)
                if times:
                    print(f'  {title} p50  {times[(len(times)-1)//2]:.1f} ms')
        for pair in scores.get('paired', []):
            print(f"\n{pair['candidate']!r} minus {pair['baseline']!r} · "
                  f"{pair['units']} {scores['bootstrap']['unit']} groups")
            for name, metric in pair['metrics'].items():
                bounds = metric['ci95']
                interval = 'too few groups' if bounds is None else f'95% CI [{bounds[0]:+.1f}, {bounds[1]:+.1f}]'
                note = ' · inconclusive' if metric['inconclusive'] else ''
                label = {'exact_pp': 'Exact (percentage points)', 'wait_ms': 'Mean wait (ms)',
                         'sendable_pp': 'Sendable (percentage points)',
                         'wait_and_edit_minutes_per_100': 'Wait and edit (min/100)'}[name]
                print(f"  {label}  {metric['delta']:+.1f}  {interval}{note}")
    return 0 if scores['complete'] else 1


def report(args):
    path = args.path
    if path is None:
        path = max(RESULTS.glob('derby-*.json'), key=lambda p: p.stat().st_mtime_ns, default=None)
        if path is None:
            raise ValueError('No saved Derby runs. Pass a raw report path or run ./derby demo.')
    print(f'Report: {path}', file=sys.stderr)
    return summarize(path.read_bytes(), args.json, args.scorer, args.human_dir)


def run(args):
    human_dir = getattr(args, 'human_dir', None)
    corpus = None
    if args.command == 'run':
        if args.suite == 'human-v1' and not args.simulate and not args.allow_human_audio:
            raise ValueError('Live apps may transmit recordings. Confirm permission for every app '
                             'and provider before adding --allow-human-audio.')
        if args.suite != 'human-v1' and (human_dir or args.allow_human_audio):
            raise ValueError('Human audio options require --suite human-v1.')
        if args.suite != 'v1' or args.repeats > 1:
            corpus = suite.load(args.suite, human_dir)
    demo = args.command == 'demo'
    calibration = args.command == 'calibrate'
    if demo:
        mode = 'demo'
    else:
        simulate = getattr(args, 'simulate', False)
        mode = '--simulate' if simulate else '--calibrate' if calibration else '--guided-live'
        default = EXAMPLE if simulate and args.apps is None else CONFIG
        apps = load_apps(args.config or default, args.apps)
        binary = build()
        if not simulate:
            native(binary, '--check', apps)
            presets.check_versions(apps, presets.discover())
            describe(apps)
            print('Use an isolated desktop and virtual input. Apps may transmit audio or change the '
                  'clipboard. Verify each app starts and stops. Use End run to cancel.', flush=True)
        if calibration:
            status, _ = native(binary, mode, apps)
            if not status:
                print('Calibration confirmed. No text or timing was saved.')
            return status

    if corpus:
        mode = '--simulate-suite' if simulate else '--guided-suite'
        print(f'{corpus.protocol} · {len(corpus.rows)} clips × {args.repeats} rounds × {len(apps)} apps',
              flush=True)
        apps = dict(apps=apps, protocol=corpus.protocol, directory=str(corpus.directory),
                    manifest=corpus.manifest, repeats=args.repeats,
                    allowHumanAudio=args.allow_human_audio and not simulate)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    path = args.output or RESULTS / f'derby-{stamp}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    # Reserve a private file before any live trial. Never truncate earlier evidence.
    with open(path, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
        try:
            if demo:
                proc = subprocess.run([sys.executable, 'bench.py'], cwd=ROOT, stdout=subprocess.PIPE)
                status, raw = proc.returncode, proc.stdout
            else:
                status, raw = native(binary, mode, apps)
            if not raw:
                return status or 2
            out.write(raw)
        finally:
            if not out.tell():
                path.unlink(missing_ok=True)
    print(f'Saved {path}', file=sys.stderr)
    result = summarize(raw, human_dir=human_dir)
    return status or result


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    tools = {'import-human': 'prepare a private human-v1 suite from local files',
             'validate': 'check a raw report', 'review': 'time edits or judge sendability blind',
             'compare': 'compare two offline detail-v1 inputs'}
    if argv and argv[0] in tools:
        script = 'human' if argv[0] == 'import-human' else argv[0]
        return subprocess.call([sys.executable, str(ROOT / (script + '.py')), *argv[1:]])
    parser = argparse.ArgumentParser(prog='derby', description=__doc__)
    parser.add_argument('--version', action='version', version='Dictation Derby 0.4')
    commands = parser.add_subparsers(dest='command', required=True)
    for name, help_text in [
        ('doctor', 'check the Mac, loopback, access and configured bindings'),
        ('setup', 'create or replace a local app configuration interactively'),
        ('calibrate', 'supervise an unscored warmup in each app'),
        ('run', 'calibrate then run a supervised benchmark, or simulate'),
        ('demo', 'run the portable scripted fixtures'),
    ]:
        cmd = commands.add_parser(name, help=help_text)
        if name != 'demo':
            cmd.add_argument('--config', type=Path, help='native config (default: results/apps.json)')
        if name in ('setup', 'calibrate', 'run'):
            cmd.add_argument('--apps', help='comma-separated IDs in the desired order')
        if name in ('run', 'demo'):
            cmd.add_argument('-o', '--output', type=Path, help='new private raw report file')
        if name == 'run':
            cmd.add_argument('--suite', choices=suite.NAMES, default='v1')
            cmd.add_argument('--repeats', type=int, choices=range(1, suite.MAX_REPEATS + 1), default=1)
            cmd.add_argument('--human-dir', type=Path, help='local human-v1 directory')
            cmd.add_argument('--allow-human-audio', action='store_true',
                             help='confirm permission to play recordings into all selected apps and providers')
            cmd.add_argument('--simulate', action='store_true', help='headless example apps unless selected')
    cmd = commands.add_parser('report', help='summarize a raw report or the latest default run')
    cmd.add_argument('path', nargs='?', type=Path)
    cmd.add_argument('--human-dir', type=Path, help='local human-v1 directory')
    cmd.add_argument('--json', action='store_true', help='emit diagnostics without transcripts')
    cmd.add_argument('--scorer', choices=diagnostics.VERSIONS, default=diagnostics.VERSION)
    for name, help_text in tools.items():
        commands.add_parser(name, help=help_text)
    args = parser.parse_args(argv)
    try:
        if args.command == 'report':
            return report(args)
        if args.command == 'doctor':
            return doctor(build(), args.config)
        if args.command == 'setup':
            return setup(build(), args)
        return run(args)
    except (EOFError, KeyboardInterrupt):
        print('Cancelled.', file=sys.stderr)
        return 130
    except (OSError, ValueError) as exc:
        print(f'Derby: {exc}', file=sys.stderr)
        return 2
