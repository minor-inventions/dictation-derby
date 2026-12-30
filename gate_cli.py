"""Release checks and local regression history. Only rerun can invoke an adapter."""
import argparse
import json
from pathlib import Path
import sys

import baseline_store
import gate_policy
import gate_report
import provenance
import regression
import suite

STATUS = {'pass': 0, 'fail': 1, 'inconclusive': 3}


def _store(p):
    p.add_argument('--store', type=Path, default=suite.ROOT / 'results' / 'checks',
                   help='private baseline and history directory (default results/checks)')


def _output(p):
    p.add_argument('--json', action='store_true', help='emit structured data to stdout')
    p.add_argument('--html', type=Path, help='save an additional offline report at a fresh path')


def _options(argv):
    command = argv[0]
    p = argparse.ArgumentParser(prog='derby ' + command, allow_abbrev=False)
    if command == 'baseline':
        sub = p.add_subparsers(dest='action', required=True)
        save = sub.add_parser('save', help='save an immutable private snapshot', allow_abbrev=False)
        save.add_argument('name')
        save.add_argument('report', type=Path)
        save.add_argument('--app', '--baseline-app', help='exact baseline app, model or pipeline name')
        save.add_argument('--human-dir', type=Path)
        for parser in (save, sub.add_parser('list', help='list saved baselines', allow_abbrev=False)):
            _store(parser)
            parser.add_argument('--json', action='store_true')
    else:
        _store(p)
        if command == 'history':
            p.add_argument('name', help='saved baseline name')
            _output(p)
        else:
            p.add_argument('candidate', type=Path, help='raw Derby report')
            source = p.add_mutually_exclusive_group(required=True)
            source.add_argument('--against', metavar='NAME', help='saved baseline')
            source.add_argument('--against-file', type=Path, help='raw baseline report without saving history')
            p.add_argument('--baseline-app', help='exact baseline entry for --against-file')
            p.add_argument('--candidate-app', help='exact candidate app, model or pipeline name')
            p.add_argument('--human-dir', type=Path)
            p.add_argument('--policy', type=Path, help='threshold file (default ./derby.yaml or built-in limits)')
            if command == 'check':
                p.description = 'Exit 0 pass, 1 fail, 2 invalid input, 3 inconclusive.'
                p.add_argument('--no-history', action='store_true', help='do not append local check history')
                _output(p)
            else:
                import rerun
                rerun.options(p)
    return p.parse_args(argv[1:])


def _json(value):
    print(json.dumps(value, indent=2, allow_nan=False))


def _save_page(path, html):
    import race_html
    race_html.save(path, html)


def _baseline(args):
    if args.action == 'save':
        item = baseline_store.save(args.store, args.name, args.report.read_bytes(), args.app, args.human_dir)
        if args.json:
            _json(item)
        else:
            print(f"Saved private baseline {item['name']} · {item['protocol']} · {item['input_sha256'][:12]}")
        return
    rows = baseline_store.baselines(args.store)
    if args.json:
        _json(rows)
    elif not rows:
        print('No saved baselines.')
    else:
        for row in rows:
            print(f"{row['name']} · {gate_report._clean(row['app'])!r} · {row['protocol']} · {row['mode']} · "
                  f"{row['timestamp']} · {row['input_sha256'][:12]}")


def _check(args, retry):
    policy = gate_policy.load(args.policy)
    if args.against is not None:
        if args.baseline_app is not None:
            raise ValueError('Saved baselines already select an app. Use --baseline-app with --against-file.')
        before, app = baseline_store.load(args.store, args.against)
    else:
        before, app = args.against_file.read_bytes(), args.baseline_app
    after = args.candidate.read_bytes()
    result = regression.evaluate(before, after, app, args.candidate_app, args.human_dir, policy)
    result.update(thresholds=policy, derby_version=provenance.VERSION)
    if retry:
        import rerun
        return rerun.run(args, result, after)
    if args.html:
        _save_page(args.html, gate_report.html(result))
    if args.against is not None and not args.no_history:
        baseline_store.record(args.store, args.against, result)
    if args.json:
        _json(result)
    else:
        print(gate_report.render(result))
    return STATUS[result['decision']]


def main(argv):
    args = _options(argv)
    try:
        if argv[0] == 'baseline':
            _baseline(args)
        elif argv[0] == 'history':
            rows = baseline_store.history(args.store, args.name)
            if args.html:
                _save_page(args.html, gate_report.history_html(rows))
            if args.json:
                _json(rows)
            else:
                print(gate_report.history(rows))
        else:
            return _check(args, argv[0] == 'rerun')
        return 0
    except KeyboardInterrupt:
        print('Cancelled. Check any provider usage before retrying.', file=sys.stderr)
        return 130
    except (OSError, ValueError) as exc:
        print('Derby: ' + gate_report._clean(str(exc)), file=sys.stderr)
    except (TypeError, KeyError, AttributeError, OverflowError, IndexError):
        print('Derby: Invalid input. Check both raw reports with ./derby validate.', file=sys.stderr)
    return 2
