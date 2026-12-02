"""Render a batch of Kokoro speech in a short-lived, CPU-limited process."""
import json
import os
import sys
import wave
from pathlib import Path


def voice_language(voice):
    return 'en-gb' if voice.startswith(('bf_', 'bm_')) else 'en-us'


def main():
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    model_dir = Path(os.environ.get('KOKORO_MODEL_DIR', '/opt/openshorts/kokoro'))
    options = ort.SessionOptions()
    options.intra_op_num_threads = max(1, min(2, int(os.environ.get('OMP_NUM_THREADS', '2'))))
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model_dir / 'kokoro-v1.0.int8.onnx'), sess_options=options,
                                   providers=['CPUExecutionProvider'])
    engine = Kokoro.from_session(session, str(model_dir / 'voices-v1.0.bin'))
    for item in json.load(sys.stdin):
        audio, rate = engine.create(item['text'], voice=item['voice'], lang=voice_language(item['voice']))
        if not len(audio) or not np.isfinite(audio).all():
            raise ValueError('Kokoro returned invalid audio')
        pcm = (np.clip(audio, -1, 1) * 32767).astype('<i2').tobytes()
        with wave.open(item['path'], 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(rate)
            output.writeframes(pcm)


if __name__ == '__main__':
    main()
