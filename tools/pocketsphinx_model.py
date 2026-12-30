"""Optional offline reference adapter for Derby's verified mono PCM16 WAVs."""
import sys
import wave

import numpy as np
from pocketsphinx import Decoder
import soxr


def recognize(path):
    with wave.open(path, 'rb') as source:
        if source.getnchannels() != 1 or source.getsampwidth() != 2:
            raise ValueError('Expected mono PCM16 audio.')
        rate = source.getframerate()
        samples = np.frombuffer(source.readframes(source.getnframes()), dtype='<i2')
    if rate != 16000:
        samples = soxr.resample(samples, rate, 16000)
    decoder = Decoder(samprate=16000)
    decoder.start_utt()
    decoder.process_raw(samples.tobytes(), full_utt=True)
    decoder.end_utt()
    result = decoder.hyp()
    if result is None:
        raise ValueError('No speech recognized.')
    return result.hypstr


if __name__ == '__main__':
    print(recognize(sys.argv[1]))
