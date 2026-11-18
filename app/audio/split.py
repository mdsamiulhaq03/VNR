"""Cut one piece of speech back into its sentences.

Several sentences are made in ONE VoiceStudio request (OmniVoice costs about the same per
request however long the text is), but the screen highlights sentence by sentence. So the
audio is cut at the pause nearest to where each sentence should end, judged by its share
of the text. The pieces are played back to back, so the cuts are never heard.
"""
from __future__ import annotations

import numpy as np

FRAME = 0.02          # s: loudness is measured in 20 ms frames
SEARCH = 0.35         # search this share of a sentence's length around the expected cut


def split_at_pauses(data: np.ndarray, sr: int, weights: list[float]) -> list[np.ndarray]:
    """data cut into len(weights) consecutive pieces, piece i about weights[i] of the
    whole, each cut moved to the quietest moment nearby. The pieces join back into data."""
    n = len(weights)
    if n <= 1 or len(data) == 0:
        return [data]
    total = float(sum(weights)) or 1.0
    hop = max(1, int(sr * FRAME))
    frames = len(data) // hop
    if frames < 2 * n:                    # too short to find pauses: proportional cuts
        loud = None
    else:
        x = data[:frames * hop].reshape(frames, hop)
        loud = np.sqrt((x * x).mean(axis=1))
    cuts, acc, prev = [], 0.0, 0
    for w in weights[:-1]:
        acc += w
        target = int(len(data) * acc / total)
        cut = target
        if loud is not None:
            reach = int(len(data) * (w / total) * SEARCH)
            lo = max(prev + hop, target - reach) // hop
            hi = min(len(data) - hop, target + reach) // hop
            if hi > lo:
                win = loud[lo:hi]
                # quietest frame, ties broken by closeness to the expected cut
                dist = np.abs(np.arange(lo, hi) * hop - target) / max(1, reach)
                cut = int((lo + int(np.argmin(win + dist * win.max() * 0.15))) * hop)
        cut = min(max(cut, prev + 1), len(data) - 1)
        cuts.append(cut)
        prev = cut
    return np.split(data, cuts)
