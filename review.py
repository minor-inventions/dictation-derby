"""Blind, randomized editing pass over a complete v1 report."""
import json
import random
import sys
import time

from bench import MANIFEST, corpus, edits, summary


def review(report, edit, seed):
    targets = {r['id']: r['target'] for r in corpus()}
    if report['manifest'] != MANIFEST or report['protocol'] != 'v1':
        raise ValueError('wrong corpus')
    if report.get('mode') == 'native-simulation':
        raise ValueError('simulation is for runner checks only')
    tasks = []
    for app in report['reports']:
        rows = app['trials']
        if ([r['id'] for r in rows] != list(targets) or
                any(r['status'] != 'ok' for r in rows)):
            raise ValueError('review requires complete successful runs')
        if report.get('mode') == 'native-key-event':
            for row in rows:
                row['edits'] = edits(targets[row['id']], row['text'])
        tasks.extend(rows)
    random.Random(seed).shuffle(tasks)
    for row in tasks:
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
    with open(sys.argv[1]) as f:
        report = json.load(f)
    print(json.dumps(review(report, interactive(), random.SystemRandom().getrandbits(32)), indent=2))
