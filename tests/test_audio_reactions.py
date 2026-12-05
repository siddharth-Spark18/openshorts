import math
import shutil
import struct
import wave

import pytest

import audio_reactions


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg unavailable')
def test_reactions_find_relative_audio_peak_and_ignore_steady_volume(tmp_path):
    source = tmp_path / 'stream.wav'
    rate = 2000
    with wave.open(str(source), 'wb') as output:
        output.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        for second in range(30):
            amplitude = 18000 if second == 17 else 1000
            output.writeframes(b''.join(struct.pack('<h', int(amplitude * math.sin(2 * math.pi * 200 * i / rate)))
                                        for i in range(rate)))
    assert audio_reactions.find_reactions(str(source)) == [17]


def test_reaction_window_reservation_preserves_viewer_signal():
    windows = [{'id': str(i), 'start': i * 10, 'end': i * 10 + 10} for i in range(4)]
    hints = audio_reactions.peaks_by_window(windows, [32])
    selected = audio_reactions.promote_reaction_window(windows[:2], windows, hints, {'1': {}}, 2)
    assert {w['id'] for w in selected} == {'1', '3'}
    assert audio_reactions.promote_reaction_window(windows[:2], windows, {}, {}, 2) == windows[:2]


def test_reaction_window_never_displaces_viewer_clips():
    windows = [{'id': str(i), 'start': i * 10, 'end': i * 10 + 10} for i in range(3)]
    selected = audio_reactions.promote_reaction_window(windows[:2], windows, {'2': [22]},
                                                       {'0': {}, '1': {}}, 2)
    assert selected == windows[:2]
