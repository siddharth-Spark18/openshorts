"""Synthesize a batch with a locally installed Mithi model in one process."""
import importlib.util
import json
import os
import sys
from pathlib import Path


def main():
    import numpy as np
    import torch

    torch.set_num_threads(max(1, min(2, int(os.environ.get('OMP_NUM_THREADS', '2')))))
    model_dir = Path(os.environ.get('MITHI_MODEL_DIR', '/opt/openshorts/mithi')).resolve()
    model_file = model_dir / 'run.py'
    if not model_file.is_file():
        raise RuntimeError('Mithi model is not installed')
    spec = importlib.util.spec_from_file_location('openshorts_mithi_model', model_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = module.Mithi(model_dir, device='cpu')
    for item in json.load(sys.stdin):
        audio = engine.synthesize(item['text'], lang='hi', voice=item['voice'])
        if not len(audio) or not np.isfinite(audio).all():
            raise ValueError('Mithi returned invalid audio')
        engine.save(audio, item['path'])


if __name__ == '__main__':
    main()
