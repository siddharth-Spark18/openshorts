"""Find unusually loud moments in a source as optional clip-selection hints."""
import array
import math
import os
import statistics
import subprocess
import tempfile


def find_reactions(path):
    """Return up to 12 one-second peaks, relative to the input media start.

    Decode to a low-rate mono scratch file to keep memory bounded on long
    recordings. A peak is relative to the source's typical level, so the
    absolute playback volume alone does not select an entire stream.
    """
    with tempfile.TemporaryDirectory(prefix='openshorts-reactions-') as folder:
        pcm = os.path.join(folder, 'audio.pcm')
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-threads', '1', '-i', path,
                        '-vn', '-ac', '1', '-ar', '2000', '-f', 's16le', pcm],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=1800)
        levels = []
        with open(pcm, 'rb') as audio:
            while chunk := audio.read(4000):
                samples = array.array('h')
                samples.frombytes(chunk[:len(chunk) - len(chunk) % 2])
                if not samples:
                    break
                levels.append(math.sqrt(sum(value * value for value in samples) / len(samples)) / 32768)
    if not levels:
        return []
    baseline = statistics.median(levels)
    threshold = max(0.03, baseline * 3)
    candidates = sorted((i for i, level in enumerate(levels) if level >= threshold),
                        key=lambda i: levels[i], reverse=True)
    peaks = []
    for second in candidates:
        if all(abs(second - other) >= 10 for other in peaks):
            peaks.append(second)
            if len(peaks) == 12:
                break
    return sorted(peaks)


def peaks_by_window(windows, peaks):
    return {window['id']: [peak for peak in peaks if window['start'] <= peak < window['end']]
            for window in windows if any(window['start'] <= peak < window['end'] for peak in peaks)}


def promote_reaction_window(shortlist, ranked, hints, viewer_heat, target):
    """Reserve at most one candidate for a reaction, preserving viewer evidence."""
    if not hints or target <= 0 or any(w['id'] in hints for w in shortlist):
        return shortlist
    candidate = next((w for w in ranked if w['id'] in hints), None)
    if candidate is None:
        return shortlist
    result = list(shortlist)
    if len(result) < target:
        result.append(candidate)
    else:
        for index in range(len(result) - 1, -1, -1):
            if result[index]['id'] not in viewer_heat:
                result[index] = candidate
                break
    return result
