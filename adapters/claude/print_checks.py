"""Opt-in inspection of the actual exported mesh. Coordinates below are mm."""

from pathlib import Path
import math
import struct
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import numpy as np

LIMIT = 64 * 1024 * 1024


def profile(options):
    args = dict(options)
    if args.keys() - {"bed_mm", "min_wall_mm", "min_gap_mm", "scale_tolerance_mm"}:
        raise ValueError(
            "Expected bed_mm, min_wall_mm, min_gap_mm or scale_tolerance_mm"
        )
    for k, v in args.items():
        values = v if k == "bed_mm" else [v]
        if (
            not isinstance(values, list)
            or len(values) != (3 if k == "bed_mm" else 1)
            or not all(
                type(x) in (int, float) and math.isfinite(x) and x > 0 for x in values
            )
        ):
            raise ValueError(f"Invalid {k}: use positive mm, XYZ for bed_mm")
    return args


def read_mesh(path):
    path = Path(path)
    if path.stat().st_size > LIMIT:
        raise ValueError("File exceeds inspection limit")
    if path.suffix.lower() == ".stl":
        data = path.read_bytes()
        if len(data) >= 84 and 84 + 50 * struct.unpack_from("<I", data, 80)[0] == len(
            data
        ):
            records = np.frombuffer(data, dtype="<3f4,(3,3)f4,u2", offset=84)
            return records["f1"].astype(float), "unitless (assumed mm)"
        points = [
            list(map(float, row.split()[1:]))
            for row in data.decode("ascii").splitlines()
            if row.strip().lower().startswith("vertex ")
        ]
        return np.array(points).reshape(-1, 3, 3), "unitless (assumed mm)"

    with ZipFile(path) as archive:
        models = [
            f for f in archive.infolist() if f.filename.lower().endswith(".model")
        ]
        if len(models) != 1 or models[0].file_size > LIMIT:
            raise ValueError("Expected one bounded 3MF model")
        root = ET.fromstring(archive.read(models[0]))
    unit = root.get("unit", "millimeter").lower()
    scale = dict(
        micron=0.001, millimeter=1, centimeter=10, meter=1000, inch=25.4, foot=304.8
    )[unit]
    objects = {o.attrib["id"]: o for o in root.findall("{*}resources/{*}object")}
    meshes = []
    count = 0

    def expand(item, parent, stack):
        nonlocal count
        key = item.attrib["objectid"]
        if key in stack or len(stack) > 32:
            raise ValueError("Invalid component tree")
        transform = np.eye(4)
        if "transform" in item.attrib:
            transform[:, :3] = np.array(
                item.attrib["transform"].split(), float
            ).reshape(4, 3)
        transform = transform @ parent
        obj = objects[key]
        mesh = obj.find("{*}mesh")
        if mesh is None:
            children = obj.findall("{*}components/{*}component")
            if not children:
                raise ValueError("Unsupported 3MF object")
            for c in children:
                expand(c, transform, stack + [key])
            return
        vertices = np.array(
            [[v.attrib[k] for k in "xyz"] for v in mesh.find("{*}vertices")], float
        )
        faces = np.array(
            [
                [t.attrib[k] for k in ("v1", "v2", "v3")]
                for t in mesh.find("{*}triangles")
            ],
            int,
        )
        count += len(faces)
        if count > 500000 or faces.min() < 0 or faces.max() >= len(vertices):
            raise ValueError("Invalid or excessive mesh")
        points = (vertices @ transform[:3, :3] + transform[3, :3]) * scale
        meshes.append(points[faces])

    for item in root.findall("{*}build/{*}item"):
        expand(item, np.eye(4), [])
    return np.concatenate(meshes), unit


def _candidate_pairs(lo, hi, qlo, qhi):
    """Vectorized traversal of a bounding volume hierarchy. No dense N² table."""
    nodes = []
    centers = (lo + hi) / 2

    def build(ids):
        index = len(nodes)
        nodes.append(None)
        low, high = lo[ids].min(0), hi[ids].max(0)
        if len(ids) <= 8:
            children = None
        else:
            axis = np.ptp(centers[ids], axis=0).argmax()
            mid = len(ids) // 2
            order = ids[np.argpartition(centers[ids, axis], mid)]
            children = (build(order[:mid]), build(order[mid:]))
        nodes[index] = (low, high, children, ids if children is None else None)
        return index

    build(np.arange(len(lo)))
    stack = [(0, np.arange(len(lo)))]
    aa, bb = [], []
    total = 0
    while stack:
        index, src = stack.pop()
        low, high, children, ids = nodes[index]
        src = src[((qlo[src] <= high) & (qhi[src] >= low)).all(axis=1)]
        if not len(src):
            continue
        if children is not None:
            stack.extend((child, src) for child in children)
            continue
        for offset in range(0, len(src), 2048):
            chunk = src[offset : offset + 2048]
            mask = ((qlo[chunk, None] <= hi[ids]) & (qhi[chunk, None] >= lo[ids])).all(
                axis=2
            )
            i, j = np.nonzero(mask)
            keep = chunk[i] != ids[j]
            aa.append(chunk[i[keep]])
            bb.append(ids[j[keep]])
            total += int(keep.sum())
            if total > 5000000:
                raise ValueError("Dense mesh exceeds full inspection budget")
            if len(aa) >= 128:
                yield np.concatenate(aa), np.concatenate(bb)
                aa, bb = [], []
    if aa:
        yield np.concatenate(aa), np.concatenate(bb)


def _dot(a, b):
    return np.einsum("ij,ij->i", a, b)


def _rays(origins, directions, targets, strict=False):
    a = targets[:, 0]
    u, v = targets[:, 1] - a, targets[:, 2] - a
    h = np.cross(directions, v)
    det = _dot(u, h)
    inv = np.divide(1.0, det, out=np.zeros_like(det), where=np.abs(det) > 1e-12)
    s = origins - a
    q = np.cross(s, u)
    x = _dot(s, h) * inv
    y = _dot(q, directions) * inv
    t = _dot(v, q) * inv
    eps = 1e-8 if strict else -1e-8
    return np.where(
        (x >= eps) & (y >= eps) & (x + y <= 1 - eps) & (t > 1e-7), t, np.inf
    )


def _coplanar_overlap(left, right, normals):
    # Positive area only. Adjacent triangles sharing an edge are allowed.
    good = np.ones(len(left), bool)
    for tri in (left, right):
        for k in range(3):
            axis = np.cross(normals, tri[:, (k + 1) % 3] - tri[:, k])
            a = np.einsum("ijk,ik->ij", left, axis)
            b = np.einsum("ijk,ik->ij", right, axis)
            good &= np.minimum(a.max(1), b.max(1)) - np.maximum(
                a.min(1), b.min(1)
            ) > 1e-8 * np.linalg.norm(axis, axis=1)
    return good.any()


def _all_faces(tri, normals, areas, options):
    unit = normals / np.maximum(areas[:, None], 1e-15)
    center = tri.mean(1)
    lo, hi = tri.min(1), tri.max(1)
    qlo, qhi = lo.copy(), hi.copy()
    directions = {"min_wall_mm": -1, "min_gap_mm": 1}
    for k, sign in directions.items():
        end = center + sign * unit * options.get(k, 0)
        qlo, qhi = np.minimum(qlo, end), np.maximum(qhi, end)
    errors = set()
    minima = {}
    for i, j in _candidate_pairs(lo, hi, qlo, qhi):
        overlap = ((hi[i] >= lo[j]) & (lo[i] <= hi[j])).all(1)
        if "triangle_crossing" not in errors and overlap.any():
            a, b = i[overlap], j[overlap]
            for k in range(3):
                start = tri[a, k]
                if (
                    _rays(start, tri[a, (k + 1) % 3] - start, tri[b], True) < 1 - 1e-7
                ).any():
                    errors.add("triangle_crossing")
                    break
        if "coplanar_overlap" not in errors:
            mask = overlap & (i < j) & (np.abs(_dot(unit[i], unit[j])) > 1 - 1e-12)
            a, b = i[mask], j[mask]
            if len(a):
                same = (
                    np.max(
                        np.abs(
                            np.einsum("ijk,ik->ij", tri[b] - tri[a, 0, None], unit[a])
                        ),
                        axis=1,
                    )
                    < 1e-8
                )
                if same.any() and _coplanar_overlap(
                    tri[a[same]], tri[b[same]], unit[a[same]]
                ):
                    errors.add("coplanar_overlap")
        for k, sign in directions.items():
            if k not in options or not len(i):
                continue
            t = _rays(center[i], sign * unit[i], tri[j])
            m = t.argmin()
            if t[m] < options[k] - 1e-6 and t[m] < minima.get(k, {}).get(
                "mm", math.inf
            ):
                minima[k] = dict(mm=float(t[m]), from_mm=center[i[m]].round(5).tolist())
    return sorted(errors), minima


def inspect_mesh(tri, size, options):
    if not len(tri) or len(tri) > 500000 or not np.isfinite(tri).all():
        raise ValueError("Missing, nonfinite or excessive triangles")
    extent = np.ptp(tri.reshape(-1, 3), axis=0)
    _, inverse = np.unique(tri.reshape(-1, 3), axis=0, return_inverse=True)
    ids = inverse.reshape(-1, 3)
    edges = np.stack([ids, np.roll(ids, -1, axis=1)], axis=2).reshape(-1, 2)
    _, inverse, counts = np.unique(
        np.sort(edges, axis=1), axis=0, return_inverse=True, return_counts=True
    )
    winding = np.bincount(
        inverse.ravel(), weights=np.where(edges[:, 0] < edges[:, 1], 1, -1)
    )
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    areas = np.linalg.norm(normals, axis=1)
    volume = float(np.einsum("ij,ij->", tri[:, 0] - tri[0, 0], normals) / 6)
    out = dict(
        triangles=len(tri),
        size_mm=extent.round(6).tolist(),
        signed_mm3=round(volume, 6),
        open_edges=int((counts == 1).sum()),
        nonmanifold_edges=int((counts > 2).sum()),
        flipped_edges=int(((counts == 2) & (winding != 0)).sum()),
        degenerate=int((areas < 1e-12).sum()),
    )
    errors = [
        k
        for k in ("open_edges", "nonmanifold_edges", "flipped_edges", "degenerate")
        if out[k]
    ]
    missing = []
    if volume <= 0:
        errors.append("nonpositive_volume")
    if not size or len(size) != 3:
        missing.append("scale")
    elif not np.allclose(
        extent, size, rtol=0, atol=options.get("scale_tolerance_mm", 0.1)
    ):
        errors.append("scale")
    if "bed_mm" in options and np.any(extent > np.array(options["bed_mm"]) + 1e-6):
        errors.append("bed_mm")

    problems, minima = _all_faces(tri, normals, areas, options)
    errors.extend(problems)
    errors.extend(minima)
    return dict(
        **out,
        sampled_faces=len(tri),
        violations=minima,
        errors=errors,
        unchecked=missing,
        verdict="fail" if errors else "incomplete" if missing else "pass",
        scope="All faces screened for proper crossings and coplanar overlap. Normal rays sample centroids only, not minimum clearance.",
    )
