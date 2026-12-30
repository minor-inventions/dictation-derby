"""Private run metadata. No app preferences, device IDs, paths or environment dump."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess

import presets
import reports

ROOT = Path(__file__).resolve().parent
VERSION = '0.10'
FIELDS = {'build', 'model', 'cleanup', 'vocabulary'}


def _label(value):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value) > 160:
        raise ValueError('Use nonblank printable settings labels of at most 160 characters.')
    return value


def settings(path, apps):
    """Translate local IDs to the names retained by the native runner."""
    if path is None:
        return {}
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError('Expected a settings JSON file of at most 64 KiB.')
    data = reports.loads(path.read_bytes())
    if not isinstance(data, dict) or not data or data.keys() - {'network', 'apps'}:
        raise ValueError('Settings accept only network and apps.')
    result = {}
    if 'network' in data:
        result['network'] = _label(data['network'])
    if 'apps' in data:
        names = {presets.app_id(app): app['name'] for app in apps}
        rows = data['apps']
        if not isinstance(rows, dict) or not rows or rows.keys() - names.keys():
            raise ValueError('Use selected app IDs as keys in settings.apps.')
        result['settings'] = {}
        for key, row in rows.items():
            if not isinstance(row, dict) or not row or row.keys() - FIELDS:
                raise ValueError('Use only build, model, cleanup and vocabulary labels per app.')
            result['settings'][names[key]] = {k: _label(v) for k, v in row.items()}
    return result


def _read(*args):
    try:
        return subprocess.check_output(args, cwd=ROOT, stderr=subprocess.DEVNULL,
                                       timeout=3, text=True).strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None


def capture(binary, labels):
    """Take a snapshot before calibration. Release archives may lack a Git checkout."""
    record = dict(schema='derby-run-v1', derby_version=VERSION,
                  started_utc=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                  architecture=platform.machine(), **labels)
    if platform.system() == 'Darwin':
        model = _read('/usr/sbin/sysctl', '-n', 'hw.model')
        if model:
            record['hardware'] = model
    if (ROOT / '.git').exists():
        revision = _read('git', 'rev-parse', '--verify', 'HEAD')
        if revision:
            record['revision'] = revision
            status = _read('git', 'status', '--porcelain', '--untracked-files=normal')
            if status is not None:
                record['dirty'] = bool(status)
    record['runner_sha256'] = hashlib.sha256(Path(binary).read_bytes()).hexdigest()
    return record


def attach(raw, record):
    data = reports.loads(raw)
    data['provenance'] = record
    return (json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode()
