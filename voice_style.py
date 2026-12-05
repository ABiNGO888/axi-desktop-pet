"""Bounded streaming pitch effect, output only; sample count stays unchanged.
Two overlapping delay taps with Hann crossfades. No recording, no network.
This is a stylized pitch effect, not a trained child voice or formant model.
"""
import math
import numpy as np

DEFAULT_PITCH = 0.0


def clamp_pitch(value):
    try: n=float(value)
    except (ValueError,TypeError): return DEFAULT_PITCH
    return max(0.,min(2.,n)) if math.isfinite(n) else DEFAULT_PITCH


def brighten(samples, rate, semitones=2.0):
    """Apply pitch brightening effect to audio samples."""
    if semitones <= 0 or not len(samples):
        return samples
    effect = PitchEffect(semitones=semitones, rate=rate)
    pcm = np.rint(np.clip(samples, -32768, 32767)).astype('<i2').tobytes()
    processed = effect.process(pcm)
    return np.frombuffer(processed, dtype='<i2').astype(np.float32)


class PitchEffect:
    def __init__(self, semitones=DEFAULT_PITCH, rate=48000):
        self.semitones=clamp_pitch(semitones)
        self.window=max(2,round(rate*.032))
        self.ratio=2**(self.semitones/12.)
        self.history=np.zeros(self.window+2,dtype=np.float32)
        self.phase=0.
        self.max_delay_seconds=self.window/rate if self.semitones else 0.

    def reset(self):
        self.history.fill(0.); self.phase=0.

    def process(self, pcm):
        if not self.semitones or not pcm: return pcm
        x=np.frombuffer(pcm,dtype='<i2').astype(np.float32)
        n=len(x); h=len(self.history)
        signal=np.concatenate((self.history,x))
        t=np.arange(n,dtype=np.float64)
        phase=(self.phase+t*(self.ratio-1.)/self.window)%1.
        other=(phase+.5)%1.
        a=h+t-self.window*(1.-phase)
        b=h+t-self.window*(1.-other)
        def tap(index):
            left=index.astype(np.int64); frac=index-left
            return signal[left]*(1.-frac)+signal[np.minimum(left+1,len(signal)-1)]*frac
        weight=np.sin(np.pi*phase)**2
        y=tap(a)*weight+tap(b)*(1.-weight)
        self.history=signal[-h:].copy()
        self.phase=(self.phase+n*(self.ratio-1.)/self.window)%1.
        return np.rint(np.clip(y,-32768,32767)).astype('<i2').tobytes()
