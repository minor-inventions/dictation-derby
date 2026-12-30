"""Blind, randomized editing pass over a complete v1 report."""
import argparse
import json
import random
from pathlib import Path
import time

import reports
from bench import MANIFEST, corpus, edits, summary


def review(report, edit, seed):
    targets = {r['id']: r['target'] for r in corpus()}
    reports.validate(report, 'v1', MANIFEST, targets, review=True)
    tasks = [row for app in report['reports'] for row in app['trials']]
    if edit is None:
        edit = interactive()
    random.Random(seed).shuffle(tasks)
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


def interactive():
    import tkinter as tk
    root = tk.Tk()
    root.title('Match the target exactly')
    target = tk.Label(root, justify='left', padx=20, pady=20)
    target.pack()
    field = tk.Text(root, width=65, height=8)
    field.pack()
    done = tk.BooleanVar()
    button = tk.Button(root, text='Accept', command=lambda: done.set(True))
    button.pack()

    def edit(reference, text):
        target.config(text=reference)
        field.delete('1.0', 'end')
        field.insert('1.0', text)
        field.focus_set()
        root.update()
        start = time.monotonic()
        while True:
            root.wait_variable(done)
            if field.get('1.0', 'end-1c') == reference:
                return round((time.monotonic()-start)*1000, 2)
            root.bell()
    return edit


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    try:
        report = reports.loads(args.report.read_bytes())
        result = review(report, None, random.SystemRandom().getrandbits(32))
    except (ValueError, OSError) as exc:
        parser.error(f'invalid report or corpus ({exc})')
    print(json.dumps(result, indent=2, allow_nan=False))
