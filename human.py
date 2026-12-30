"""Import consented WAVs, LibriSpeech or Voice Arena. No network access."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import wave

import reports

ROOT = Path(__file__).resolve().parent
DEFAULT_DIR = ROOT / 'results' / 'human-v1'
MAX_BYTES = 300 * 1024 * 1024
# data/test-00000-of-00001.parquet at the revision below. The LFS object ID
# pins the exact Parquet bytes, independently of the local decoded WAV hashes.
ARENA_REV = 'ab671bb28d33defac2955fda2a588e75599a368b'
ARENA_SHA = '0b13f09bc5f5a326df0a7b002159b627ddcba37af0f19bbc413934c3a0bbfe80'
ARENA_COUNT = 151
LIBRI_SHA = '39fde525e59672dc6d1551919b1478f724438a95aa55f874b576be21967e6c23'
LIBRI_COUNT = 12


def _read(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('expected a regular file within the size limit')
    with path.open('rb') as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError('input exceeds size limit')
    return data


def _audio_format(rate, frames, channels):
    if channels != 1 or not 8000 <= rate <= 48000 or not 0 < frames <= rate * 120:
        raise ValueError('expected mono 8–48 kHz audio up to 120 seconds')


def _local(source):
    rows = reports.loads(_read(source, 8 * 1024 * 1024))
    if not isinstance(rows, list) or not 1 <= len(rows) <= 256:
        raise ValueError('expected a JSON array with 1–256 cases')
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('expected a case object')
        name = row.get('audio')
        if (not isinstance(name, str) or Path(name).name != name or '\\' in name
                or not name.lower().endswith('.wav')):
            raise ValueError('audio must be a WAV filename beside the input JSON')
        raw = _read(source.parent / name, 12 * 1024 * 1024)
        rate, samples = _pcm(raw)
        yield row.get('target'), row.get('speaker'), row.get('category'), rate, samples, dict(source='local')


def _pcm(raw):
    # afconvert writes WAVE_FORMAT_EXTENSIBLE even for mono PCM. Python
    # before 3.12 needs the legacy tag. Check the subtype GUID first.
    if (raw[12:22] == b'fmt \x28\0\0\0\xfe\xff' and raw[34:40] == b'\x10\0\x16\0\x10\0'
            and raw[44:60] == bytes.fromhex('0100000000001000800000aa00389b71')):
        raw = raw[:20] + b'\x01\0' + raw[22:]
    with wave.open(io.BytesIO(raw), 'rb') as f:
        rate, frames = f.getframerate(), f.getnframes()
        _audio_format(rate, frames, f.getnchannels())
        if f.getsampwidth() != 2 or f.getcomptype() != 'NONE':
            raise ValueError('expected PCM16 WAV')
        samples = f.readframes(frames + 1)
        if len(samples) != frames * 2:
            raise ValueError('truncated or misaligned WAV')
    return rate, samples


def _arena(source):
    raw = _read(source, 110 * 1024 * 1024)
    if hashlib.sha256(raw).hexdigest() != ARENA_SHA:
        raise ValueError('unexpected Voice Arena Parquet digest. Use the revision in HUMAN.md')
    try:
        import pyarrow.parquet as pq
        import soundfile as sf
    except ImportError as exc:
        raise ValueError('Voice Arena import requires pyarrow and soundfile. See HUMAN.md') from exc
    columns = ['audio', 'intended_text', 'speaker_id', 'domain']
    parquet = pq.ParquetFile(io.BytesIO(raw))
    if parquet.metadata.num_rows != ARENA_COUNT:
        raise ValueError('unexpected Voice Arena split length')
    for batch in parquet.iter_batches(batch_size=4, columns=columns, use_threads=False):
        for row in batch.to_pylist():
            with sf.SoundFile(io.BytesIO(row['audio']['bytes'])) as f:
                _audio_format(f.samplerate, f.frames, f.channels)
                rate = f.samplerate
                samples = bytes(f.buffer_read(f.frames, dtype='int16'))
                if len(samples) != f.frames * 2 or sys.byteorder != 'little':
                    raise ValueError('expected complete little-endian PCM16 decode')
            yield (row['intended_text'], str(row['speaker_id']), row['domain'].replace('_', '-'),
                   rate, samples, dict(source='VoiceArena/Dictation_Dataset', revision=ARENA_REV,
                                       split='test', license='CC-BY-NC-4.0'))


def _decode_flac(data):
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / 'input.flac'
        dst = Path(tmp) / 'output.wav'
        src.write_bytes(data)
        if Path('/usr/bin/afconvert').exists():
            cmd = ['/usr/bin/afconvert', '-f', 'WAVE', '-d', 'LEI16', src, dst]
        else:
            cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-i', src, '-acodec', 'pcm_s16le', dst]
        try:
            subprocess.run(cmd, capture_output=True, timeout=30, check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError('FLAC decode failed. Check afconvert or FFmpeg.') from exc
        return _pcm(_read(dst, 12 * 1024 * 1024))


def _libri_cases(stream, split=None):
    # Two bounded streaming passes allow for audio preceding its transcript.
    # Read regular members into memory only. Never extract paths from the tar.
    selected = {}
    speakers = set()
    # The original twelve speakers all occur in the first thirty. For
    # expanded sets, choose two different lengths per speaker, preserving
    # the original archive's deterministic order.
    expanded = {}

    with tarfile.open(fileobj=stream, mode='r|gz') as archive:
        for item in archive:
            match = re.fullmatch(r'LibriSpeech/test-clean/([0-9]+)/([0-9]+)/\1-\2\.trans\.txt', item.name)
            if not match or not item.isfile() or item.size > 1024 * 1024:
                continue
            speaker, chapter = match.groups()
            if split:
                expanded.setdefault(speaker, {})
            if speaker in speakers:
                continue
            for line in archive.extractfile(item).read().decode().splitlines():
                uid, _, words = line.partition(' ')
                if not re.fullmatch(f'{speaker}-{chapter}-[0-9]+', uid):
                    continue
                tokens = words.split()
                if split:
                    if 5 <= len(tokens) <= 12:
                        length = 'short'
                    elif 15 <= len(tokens) <= 30:
                        length = 'medium'
                    else:
                        continue
                    expanded[speaker].setdefault(length, (chapter, uid, words))
                    if len(expanded[speaker]) == 2:
                        speakers.add(speaker)
                        break
                elif 5 <= len(tokens) <= 12 and tokens[0] in (
                        'I', 'WE', 'HE', 'SHE', 'IT', 'YOU', 'THEY', 'THE', 'THIS'):
                    target = re.sub(r'\bi\b', 'I', words.capitalize()) + '.'
                    selected[f'LibriSpeech/test-clean/{speaker}/{chapter}/{uid}.flac'] = (uid, speaker, target)
                    speakers.add(speaker)
                    break
            if len(selected) == LIBRI_COUNT:
                return selected
    if split and len(speakers) == len(expanded) == 40:
        chosen = list(expanded)[:30] if split == 'dev' else list(expanded)[30:]
        for speaker in chosen:
            for chapter, uid, words in expanded[speaker].values():
                target = re.sub(r'\bi\b', 'I', words.capitalize()) + '.'
                selected[f'LibriSpeech/test-clean/{speaker}/{chapter}/{uid}.flac'] = (uid, speaker, target)
        return selected
    raise ValueError('not enough eligible LibriSpeech speakers')


def _librispeech(source, split=None):
    if source.is_symlink() or not source.is_file() or source.stat().st_size > 350 * 1024 * 1024:
        raise ValueError('expected the original LibriSpeech test-clean archive')
    with source.open('rb') as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
        if digest.hexdigest() != LIBRI_SHA:
            raise ValueError('unexpected LibriSpeech test-clean digest. See HUMAN.md')
        stream.seek(0)
        selected = _libri_cases(stream, split)
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode='r|gz') as archive:
            for item in archive:
                if item.name not in selected or not item.isfile() or item.size > 2 * 1024 * 1024:
                    continue
                uid, speaker, target = selected.pop(item.name)
                rate, samples = _decode_flac(archive.extractfile(item).read())
                info = dict(source='LibriSpeech', source_id=uid, revision=LIBRI_SHA,
                            split='test-clean', license='CC-BY-4.0', normalization='sentence-case-period')
                if split:
                    info.update(collection='read-v1', partition=split)
                yield (target, speaker, 'read-speech', rate, samples, info)
                if not selected:
                    return
    raise ValueError('missing selected LibriSpeech recording')


def _write(path, data):
    with path.open('xb') as f:
        path.chmod(0o600)
        f.write(data)


def _stage(folder, rows):
    manifest, speakers = [], {}
    total = 0
    for i, (target, speaker, category, rate, samples, metadata) in enumerate(rows, 1):
        if not isinstance(target, str) or not target.strip() or len(target) > 10000 or '\0' in target:
            raise ValueError(f'case {i} needs nonblank target text up to 10,000 characters')
        if not isinstance(speaker, str) or not speaker.strip():
            raise ValueError(f'case {i} needs a speaker label')
        if (not isinstance(category, str) or len(category) > 48
                or not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', category)):
            raise ValueError(f'case {i} needs a lowercase category slug up to 48 characters')
        # Rewrite the container so it cannot carry source filenames or recording metadata.
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as f:
            f.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
            f.writeframes(samples)
        audio = buf.getvalue()
        total += len(audio)
        if total > MAX_BYTES:
            raise ValueError('decoded corpus exceeds 300 MiB')
        key = f'clip-{i:03}'
        speaker_id = speakers.setdefault(speaker, f'speaker-{len(speakers) + 1:03}')
        case = dict(id=key, audio=key + '.wav', target=target, speaker=speaker_id,
                    category=category, sha256=hashlib.sha256(audio).hexdigest(), **metadata)
        _write(folder / case['audio'], audio)
        manifest.append(case)
    raw = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()
    digest = hashlib.sha256(raw).hexdigest()
    _write(folder / 'manifest.json', raw)
    _write(folder / 'manifest.sha256', (digest + '\n').encode())
    return len(manifest), len(speakers), digest


def main(argv=None):
    parser = argparse.ArgumentParser(prog='derby import-human', description=__doc__)
    parser.add_argument('source', type=Path, help='local JSON array, .tar.gz or .parquet file')
    parser.add_argument('--output', type=Path, default=DEFAULT_DIR,
                        help='new directory (default results/human-v1)')
    formats = parser.add_mutually_exclusive_group()
    formats.add_argument('--librispeech', action='store_true',
                         help='use 12 speakers from the CC BY 4.0 LibriSpeech test-clean archive')
    formats.add_argument('--voice-arena', action='store_true',
                         help='use the CC BY-NC 4.0 test split. See HUMAN.md for requirements')
    parser.add_argument('--split', choices=('dev', 'holdout'),
                        help='expanded LibriSpeech selection, 30 dev or 10 held-out speakers')
    parser.add_argument('--accept-rights', required=True, action='store_true',
                        help='confirm consent and rights for this use, including applicable license terms')
    args = parser.parse_args(argv)
    if args.split and not args.librispeech:
        parser.error('--split requires --librispeech')
    dest = args.output
    try:
        if dest.is_symlink() or dest.exists():
            raise ValueError('output already exists. Choose a new directory with --output')
        if ROOT in dest.resolve().parents and ROOT / 'results' not in dest.resolve().parents:
            raise ValueError('keep imported audio under results/ or outside this checkout')
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if args.librispeech:
            rows = _librispeech(args.source, args.split)
        else:
            rows = _arena(args.source) if args.voice_arena else _local(args.source)
        with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
            staged = Path(scratch) / 'corpus'
            staged.mkdir(mode=0o700)
            count, speakers, digest = _stage(staged, rows)
            staged.rename(dest)
    except (OSError, EOFError, tarfile.TarError, wave.Error, RuntimeError, UnicodeError) as exc:
        parser.error(f'cannot read or write the corpus ({type(exc).__name__}). Check files and permissions')
    except ValueError as exc:
        parser.error(str(exc))
    print(f'Imported {count} clips from {speakers} speakers. Keep audio, targets and reports private.')
    print(f'Manifest SHA-256  {digest}')
    if args.librispeech:
        print('LibriSpeech test-clean · read speech · CC BY 4.0 · see HUMAN.md for attribution')
    if args.voice_arena:
        print('Voice Arena test split · CC BY-NC 4.0 · see HUMAN.md for attribution and terms')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
