"""Blind review of a complete run, with separate timing and sendability tasks."""
import argparse
import json
import random
from pathlib import Path
import time

import reports
import suite
from bench import edits, summary


def review(report, edit, seed, *, human_dir=None, sendable=False):
    corpus = suite.checked(report, human_dir, review=not sendable)
    targets = corpus.targets
    if sendable:
        if report['mode'] not in ('native-key-event', 'offline-text', 'model-race', 'pipeline-race'):
            raise ValueError('Sendability requires observed native, offline, model or pipeline text.')
        for entry in report['reports']:
            if (len(entry['trials']) != len(targets) * report.get('repeats', 1)
                    or any(t['status'] != 'ok' for t in entry['trials'])):
                raise ValueError('Sendability requires complete successful runs.')
    tasks = [row for app in report['reports'] for row in app['trials']]
    if edit is None:
        edit = interactive(sendable)
    random.Random(seed).shuffle(tasks)
    if sendable:
        for row in tasks:
            vote = edit(targets[row['id']], row['text'])
            if vote not in suite.VERDICTS:
                raise ValueError('Invalid judgment.')
            row['judgment'] = vote
        report['judgment_seed'] = seed
        return report
    for row in tasks:
        row['edits'] = edits(targets[row['id']], row['text'])
        row['edit_ms'] = edit(targets[row['id']], row['text'])
    for app in report['reports']:
        rows = app['trials']
        app['summary'] = summary(rows)
        app['summary']['wait_and_edit_minutes_per_100'] = (
            sum(r['wait_ms'] + r['edit_ms'] for r in rows) / len(rows) / 600)
    report['review_seed'] = seed
    return report


def interactive(sendable=False):
    import tkinter as tk
    from tkinter.scrolledtext import ScrolledText
    root = tk.Tk()
    root.title('Could you send this unchanged?' if sendable else 'Match the target exactly')
    target = ScrolledText(root, width=72, height=10, wrap='word')
    field = ScrolledText(root, width=72, height=10, wrap='word')
    for widget, label in [(target, 'Intended text'), (field, 'Draft')]:
        tk.Label(root, text=label).pack(anchor='w')
        widget.pack(fill='both', expand=True)
    done = tk.StringVar()
    buttons = tk.Frame(root)
    buttons.pack(pady=8)
    choices = [('Sendable', 'sendable'), ('Needs editing', 'edit'),
               ('Critical error', 'critical')] if sendable else [('Accept', 'accept')]
    for title, value in choices:
        tk.Button(buttons, text=title, command=lambda v=value: done.set(v)).pack(side='left')
    root.protocol('WM_DELETE_WINDOW', lambda: done.set('cancel'))

    def edit(reference, text):
        for widget, value in [(target, reference), (field, text)]:
            widget.config(state='normal')
            widget.delete('1.0', 'end')
            widget.insert('1.0', value)
            widget.yview_moveto(0)
            if widget is target or sendable:
                widget.config(state='disabled')
        field.focus_set()
        root.update_idletasks()
        start = time.monotonic()
        while True:
            root.wait_variable(done)
            if done.get() == 'cancel':
                raise ValueError('Review cancelled.')
            if sendable:
                return done.get()
            if field.get('1.0', 'end-1c') == reference:
                return round((time.monotonic()-start)*1000, 2)
            root.bell()
    return edit


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--human-dir', type=Path)
    parser.add_argument('--sendable', action='store_true', help='judge drafts without timing edits')
    args = parser.parse_args()
    try:
        report = reports.loads(args.report.read_bytes())
        result = review(report, None, random.SystemRandom().getrandbits(32),
                        human_dir=args.human_dir, sendable=args.sendable)
    except (ValueError, OSError) as exc:
        parser.error(f'invalid report or corpus ({exc})')
    print(json.dumps(result, indent=2, allow_nan=False))
