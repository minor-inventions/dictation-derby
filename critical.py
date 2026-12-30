"""Guarded detail checks for developer-v1. No command or model execution."""


def _context(expected, observed):
    # Only periods present in the prose reference are optional. In particular,
    # don't strip punctuation from the answer itself (e.g. version separators).
    for word, actual in zip(expected, observed):
        if word.endswith('.') and actual.endswith('.'):
            actual = actual[:-1]
        if word.removesuffix('.').lower() != actual.lower():
            return False
    return True


def evaluate(row, text):
    """Check a single annotated span. A changed context needs human review."""
    if not row.get('critical'):
        return 'review'
    before, expected, after = row['target'].partition(row['critical'])
    if not expected:
        raise ValueError('critical span missing from developer target')
    left, right = before.split(), after.split()
    words = text.split()
    end = len(words) - len(right)
    if (end < len(left) or not _context(left, words[:len(left)])
            or not _context(right, words[end:])):
        return 'review'

    # Compare the whole slot, never an isolated substring of the output.
    answer = ' '.join(words[len(left):end])
    if row['caseSensitive']:
        if answer.startswith('`') and answer.endswith('`'):
            answer = answer[1:-1]
        return 'match' if answer == expected else 'mismatch'

    prose = answer.lower().replace('’', "'")
    accepted = [expected, *row['aliases']]
    return 'match' if any(prose == value.lower() for value in accepted) else 'mismatch'
