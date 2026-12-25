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


def distances(origin, direction, triangles, strict=False):
    # Möller–Trumbore intersections against a vector of candidate triangles.
    a = triangles[:, 0]
    u, v = triangles[:, 1] - a, triangles[:, 2] - a
    h = np.cross(direction, v)
    det = np.einsum("ij,ij->i", u, h)
    inv = np.divide(1.0, det, out=np.zeros_like(det), where=np.abs(det) > 1e-12)
    s = origin - a
    q = np.cross(s, u)
    x = np.einsum("ij,ij->i", s, h) * inv
    y = (q @ direction) * inv
    t = np.einsum("ij,ij->i", v, q) * inv
    eps = 1e-8 if strict else -1e-8
    return t[(x >= eps) & (y >= eps) & (x + y <= 1 - eps) & (t > 1e-7)]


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

    # Bounded screening. Never claim exhaustive wall or clearance certification.
    limit = min(len(tri), 512, max(1, 3000000 // len(tri)))
    samples = np.linspace(0, len(tri) - 1, limit, dtype=int)
    lo, hi = tri.min(axis=1), tri.max(axis=1)
    crossing = False
    minima = {}
    for i in samples:
        if areas[i] < 1e-12:
            continue
        if not crossing:
            mask = ((hi >= lo[i]) & (lo <= hi[i])).all(axis=1)
            candidates = np.flatnonzero(mask)
            candidates = candidates[~np.isin(ids[candidates], ids[i]).any(axis=1)]
            if len(candidates):
                for a, b in zip(tri[i], np.roll(tri[i], -1, axis=0)):
                    if np.any(distances(a, b - a, tri[candidates], True) < 1 - 1e-7):
                        crossing = True
                        break
        for k, sign in (("min_wall_mm", -1), ("min_gap_mm", 1)):
            if k not in options:
                continue
            origin = tri[i].mean(axis=0)
            direction = sign * normals[i] / areas[i]
            end = origin + direction * options[k]
            mask = (
                (hi >= np.minimum(origin, end)) & (lo <= np.maximum(origin, end))
            ).all(axis=1)
            if mask.any():
                hits = distances(origin, direction, tri[mask])
                if (
                    len(hits)
                    and hits.min() < options[k] - 1e-6
                    and hits.min() < minima.get(k, {}).get("mm", math.inf)
                ):
                    minima[k] = dict(
                        mm=float(hits.min()), from_mm=origin.round(5).tolist()
                    )
    if crossing:
        errors.append("triangle_crossing")
    errors.extend(minima)
    return dict(
        **out,
        sampled_faces=limit,
        violations=minima,
        errors=errors,
        unchecked=missing,
        verdict="fail" if errors else "incomplete" if missing else "pass",
        scope="Sampled proper crossings and requested normal rays. Coplanar overlap and unsampled defects may be missed.",
    )
