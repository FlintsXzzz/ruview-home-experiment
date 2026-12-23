#!/usr/bin/env python3
"""Score replayed pose predictions against ground truth: MPJPE and PA-MPJPE.

Prediction and ground-truth files are JSONL rows with matched frame ids:

    {"frame": 0, "keypoints": [[x, y, z], ...]}

Both files must have the same number of joints per frame (``--joints`` checks
the count). ``mpjpe`` is root-aligned (subtract joint ``--root``, default 0),
the standard protocol; ``mpjpe_raw`` is reported too so a translation error
cannot hide. ``pa_mpjpe`` applies the optimal similarity transform (scale,
rotation, translation) via Horn's quaternion method, so it ignores a global
scale error - report both, never PA alone.

This script scores predictions; it does not produce them. A good number is a
property of a model AND a dataset AND a split - it is never evidence of live
sensing.

Usage:
  python3 scripts/evaluate_pose.py --pred pred.jsonl --gt gt.jsonl
  python3 scripts/evaluate_pose.py --pred pred.jsonl --gt gt.jsonl --out pose.json
"""

import argparse
import json
import math
import sys
from pathlib import Path


def load(path):
    """Read JSONL keypoints into {frame: [[x,y,z], ...]}."""
    frames = {}
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError as exc:
            raise ValueError(f"line {i}: {exc}") from exc
        kp = obj.get("keypoints") if isinstance(obj, dict) else None
        if kp is None and isinstance(obj, dict):
            kp = obj.get("pose")
        if not isinstance(kp, list) or not kp:
            raise ValueError(f"line {i}: missing keypoints")
        pts = []
        for p in kp:
            if not isinstance(p, (list, tuple)) or len(p) < 2:
                raise ValueError(f"line {i}: each keypoint needs >= 2 coordinates")
            vals = [float(v) for v in p]
            while len(vals) < 3:
                vals.append(0.0)
            pts.append(vals[:3])
        frames[str(obj.get("frame", i))] = pts
    return frames


def _centroid(pts):
    n = len(pts)
    return [sum(p[i] for p in pts) / n for i in range(3)]


def root_align(pts, root=0):
    """Subtract the root joint (standard MPJPE alignment)."""
    if not pts:
        return []
    r = pts[root]
    return [[p[0] - r[0], p[1] - r[1], p[2] - r[2]] for p in pts]


def mpjpe(pred, gt):
    """Mean per-joint Euclidean error, no alignment."""
    n = min(len(pred), len(gt))
    return sum(math.dist(pred[i], gt[i]) for i in range(n)) / max(1, n)


def _quat_to_matrix(q):
    w, x, y, z = q
    return [
        [w * w + x * x - y * y - z * z, 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), w * w - x * x + y * y - z * z, 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), w * w - x * x - y * y + z * z],
    ]


def _dominant_eigenvector(n4):
    """Power iteration for the largest algebraic eigenvalue of a symmetric 4x4.

    Shifts by a Gershgorin lower bound so N + shift·I is positive semidefinite:
    the largest-magnitude eigenvalue then *is* the largest algebraic one
    (Horn's N matrix can have a bigger negative eigenvalue).
    """
    rows = [sum(abs(n4[i][j]) for j in range(4)) for i in range(4)]
    lo = min(n4[i][i] - rows[i] for i in range(4))
    shift = max(0.0, -lo) + 1e-9
    v = [0.5, 0.5, 0.5, 0.5]
    for _ in range(200):
        w = [sum((n4[i][j] + (shift if i == j else 0.0)) * v[j]
                 for j in range(4)) for i in range(4)]
        norm = math.sqrt(sum(x * x for x in w)) or 1.0
        v = [x / norm for x in w]
    return v


def similarity_fit(pred, gt):
    """Optimal (scale, R, t) mapping pred onto gt (Horn quaternion method)."""
    pb, qb = _centroid(pred), _centroid(gt)
    P = [[p[i] - pb[i] for i in range(3)] for p in pred]
    Q = [[q[i] - qb[i] for i in range(3)] for q in gt]
    S = [[sum(P[k][i] * Q[k][j] for k in range(len(P))) for j in range(3)]
         for i in range(3)]
    sxx, sxy, sxz = S[0]
    syx, syy, syz = S[1]
    szx, szy, szz = S[2]
    N = [
        [sxx + syy + szz, syz - szy, szx - sxz, sxy - syx],
        [syz - szy, sxx - syy - szz, sxy + syx, szx + sxz],
        [szx - sxz, sxy + syx, -sxx + syy - szz, syz + szy],
        [sxy - syx, szx + sxz, syz + szy, -sxx - syy + szz],
    ]
    R = _quat_to_matrix(_dominant_eigenvector(N))
    num = sum(Q[k][i] * sum(R[i][j] * P[k][j] for j in range(3))
              for k in range(len(P)) for i in range(3))
    den = sum(x * x for p in P for x in p)
    scale = num / den if den > 1e-12 else 1.0
    t = [qb[i] - scale * sum(R[i][j] * pb[j] for j in range(3))
         for i in range(3)]
    return scale, R, t


def pa_mpjpe(pred, gt):
    """Procrustes-aligned MPJPE (scale/rotation/translation invariant)."""
    if len(pred) < 3 or len(gt) < 3:
        return mpjpe(root_align(pred), root_align(gt))
    scale, R, t = similarity_fit(pred, gt)
    aligned = [[scale * sum(R[i][j] * p[j] for j in range(3)) + t[i]
                for i in range(3)] for p in pred]
    return mpjpe(aligned, gt)


def evaluate(pred_frames, gt_frames, root=0):
    """Aggregate metrics over the frames present in both files."""
    common = [k for k in gt_frames if k in pred_frames]
    if not common:
        raise ValueError("no matching frame ids between prediction and ground truth")
    first = gt_frames[common[0]]
    for key in common:
        if len(pred_frames[key]) != len(gt_frames[key]):
            raise ValueError(
                f"frame {key}: {len(pred_frames[key])} predicted joints vs "
                f"{len(gt_frames[key])} ground-truth joints")
        if len(gt_frames[key]) != len(first):
            raise ValueError(f"frame {key}: joint count differs from frame {common[0]}")

    raw, aligned, pa = [], [], []
    per_joint = [0.0] * len(first)
    for key in common:
        p, g = pred_frames[key], gt_frames[key]
        raw.append(mpjpe(p, g))
        pr, gr = root_align(p, root), root_align(g, root)
        aligned.append(mpjpe(pr, gr))
        scale, R, t = similarity_fit(p, g)
        fit = [[scale * sum(R[i][j] * q[j] for j in range(3)) + t[i]
                for i in range(3)] for q in p]
        errs = [math.dist(a, b) for a, b in zip(fit, g)]
        pa.append(sum(errs) / len(errs))
        for j, e in enumerate(errs):
            per_joint[j] += e
    n = len(common)
    return {
        "evidence_tier": "benchmark",
        "note": "Scores predictions on replayed data - never evidence of live sensing.",
        "frames": n,
        "skipped": len(gt_frames) - n,
        "joints": len(first),
        "root": root,
        "mpjpe_raw": round(sum(raw) / n, 4),
        "mpjpe": round(sum(aligned) / n, 4),
        "pa_mpjpe": round(sum(pa) / n, 4),
        "per_joint_pa": [round(e / n, 4) for e in per_joint],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pred", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--root", type=int, default=0)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    try:
        report = evaluate(load(args.pred), load(args.gt), root=args.root)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
