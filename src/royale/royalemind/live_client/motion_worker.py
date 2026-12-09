"""CPU-only ABCurves pre-roll helper. It never imports an input driver or emits OS input."""
import argparse
import json
import math
from pathlib import Path
import random
import sys


def generate(repo, seed):
    sys.path.insert(0, str(repo))
    import numpy as np
    from abcurves import ContinuousPipeline, CountTransform
    with np.load(repo / 'examples/data/human_start.npz', allow_pickle=False) as data:
        profile = data['profile_hardware'].copy()
        transform = CountTransform(float(data['radians_per_count']), y_down=True)
    # Use the CPU runtime already shipped with the desktop app. No Python
    # installation, SciPy, Numba/JIT, PyTorch or per-machine interpreter is needed.
    pipeline = ContinuousPipeline(profile, transform=transform, seed=seed,
                                  renderer_seed=seed, initial_xy=(0., 0.),
                                  model_dir=repo/'models', backend='onnx', kernel_backend='numpy')
    rng = random.Random(seed)
    while True:
        event_seed = rng.randrange(2**30)
        pipeline.reset(seed=event_seed, renderer_seed=event_seed, initial_xy=(0., 0.))
        angle = rng.uniform(-math.pi, math.pi)
        length = rng.uniform(80, 240)
        pipeline.update_target((math.cos(angle)*length, math.sin(angle)*length), timestamp_us=0)
        output = pipeline.advance(550_000)
        xy = np.asarray(output['rendered_xy'], dtype=float)
        if len(xy) < 20 or not np.isfinite(xy).all():
            continue
        delta = np.linalg.norm(np.diff(xy, axis=0), axis=1)
        active = np.flatnonzero(delta > .01)
        if len(active) < 8:
            continue
        begin, end = max(0, int(active[0])), min(len(xy)-1, int(active[-1])+1)
        xy = xy[begin:end+1] - xy[begin]
        finish = xy[-1]
        denom = float(finish @ finish)
        if denom < 25:
            continue
        # Similarity transform: rotate/scale the whole active motion, pin both ends.
        along = xy @ finish / denom
        across = (xy[:, 1]*finish[0] - xy[:, 0]*finish[1]) / denom
        shape = [[round(i/(len(xy)-1), 7), round(float(x), 7), round(float(y), 7)]
                 for i,(x,y) in enumerate(zip(along,across))]
        shape[0] = [0.,0.,0.]; shape[-1] = [1.,1.,0.]
        if max(abs(row[1]) for row in shape) > 2 or max(abs(row[2]) for row in shape) > .5:
            continue
        yield shape


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo', required=True, type=Path)
    parser.add_argument('--seed', type=int, default=20261202)
    parser.add_argument('--count', type=int, default=0)
    parser.add_argument('--bank', type=Path)
    args = parser.parse_args()
    if args.bank and args.count <= 0:
        parser.error('--bank requires a positive --count')
    shapes = []
    count = 0
    for shape in generate(args.repo.resolve(), args.seed):
        if args.bank:
            shapes.append(shape)
        else:
            print(json.dumps(dict(shape=shape), separators=(',',':')), flush=True)
        count += 1
        if args.count and count >= args.count:
            break
    if args.bank:
        args.bank.parent.mkdir(parents=True, exist_ok=True)
        args.bank.write_text(json.dumps(dict(format=1, source='https://github.com/optima-manent/ABCurves',
            revision='e197441f8d343d3b4a4069c7cae20764d0953d15', seed=args.seed, shapes=shapes),
            separators=(',',':')), encoding='utf-8')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(json.dumps(dict(error=str(exc))), flush=True)
        sys.exit(1)
