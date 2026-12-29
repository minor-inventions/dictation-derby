"""Scripted responses keyed by audio bytes. No speech recognition."""
import hashlib
import json
from pathlib import Path
import sys
import time

mode, wav, dest = sys.argv[1:]
digest = hashlib.sha256(Path(wav).read_bytes()).hexdigest()
rows = json.loads(Path(__file__).with_name('v1.json').read_text())
row = next(r for r in rows if r['sha256'] == digest)
bad = {
    'plain': 'Please send the draft before lunch.',
    'name': 'Ask Mia Chen to call back.',
    'number': 'We need 40 boxes.',
    'command': 'First line new paragraph second line.',
    'correction': 'Meet me on Monday.',
    'punctuation': 'Are you ready',
}
text = {'exact': row['target'], 'degraded': bad[row['id']]}[mode]
time.sleep(.08 if mode == 'degraded' else .01)
temp = Path(dest + '.tmp')
temp.write_text(text)
temp.replace(dest)
