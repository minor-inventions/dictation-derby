"""A deliberately small data-only subset of YAML for release thresholds."""
from pathlib import Path
import re

DEFAULTS = dict(max_wer_increase_pp=0.5, max_latency_increase_percent=10,
                max_new_critical_errors=0, min_completion_percent=100, min_groups=5)
LIMITS = dict(max_wer_increase_pp=1_000_000, max_latency_increase_percent=1_000_000,
              max_new_critical_errors=1_000_000, min_completion_percent=100,
              min_groups=1_000_000, max_exact_drop_pp=100, max_sendable_drop_pp=100)


def parse(text):
    """Accept one block of decimal thresholds, with no tags, references or coercion."""
    values = {}
    header = False
    indent = None
    for n, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r'(^| +)#.*$', '', raw).rstrip(' ')
        if not line:
            continue
        if not header:
            if line != 'thresholds:':
                raise ValueError('Start the policy with thresholds: on a line of its own.')
            header = True
            continue
        match = re.fullmatch(r'( +)([a-z_]+): +((?:0|[1-9][0-9]*)(?:\.[0-9]+)?)', line)
        if not match or (indent is not None and match[1] != indent):
            raise ValueError(f'Expected an indented numeric threshold on line {n}.')
        indent, key, token = match.groups()
        if key not in LIMITS or key in values:
            raise ValueError(f'Unknown or repeated threshold on line {n}.')
        if len(token) > 20 or (key in ('min_groups', 'max_new_critical_errors') and '.' in token):
            raise ValueError(f'Invalid precision or non-integer count for {key}.')
        value = float(token) if '.' in token else int(token)
        if not (1 if key == 'min_groups' else 0) <= value <= LIMITS[key]:
            raise ValueError(f'Threshold out of range for {key}.')
        values[key] = value
    if not values.keys() - {'min_groups'}:
        raise ValueError('Set at least one quality or completion threshold.')
    values.setdefault('min_groups', DEFAULTS['min_groups'])
    return values


def load(path=None):
    if path is None:
        path = Path('derby.yaml')
        try:
            path.lstat()
        except FileNotFoundError:
            return DEFAULTS.copy()
    if not path.is_file() or path.stat().st_size > 16384:
        raise ValueError('Expected a policy file up to 16 KiB.')
    return parse(path.read_text(encoding='utf-8'))
