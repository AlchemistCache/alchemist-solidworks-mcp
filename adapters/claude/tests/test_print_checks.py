from pathlib import Path
import sys
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from print_checks import inspect_mesh, profile, read_mesh  # noqa: E402


def cube():
    pts = np.array(
        [
            [0, 0, 0],
            [1, 0, 0],
            [1, 1, 0],
            [0, 1, 0],
            [0, 0, 1],
            [1, 0, 1],
            [1, 1, 1],
            [0, 1, 1],
        ],
        float,
    )
    return pts[
        [
            [0, 2, 1],
            [0, 3, 2],
            [4, 5, 6],
            [4, 6, 7],
            [0, 1, 5],
            [0, 5, 4],
            [1, 2, 6],
            [1, 6, 5],
            [2, 3, 7],
            [2, 7, 6],
            [3, 0, 4],
            [3, 4, 7],
        ]
    ]


def test_print_defects():
    tri = cube()

    def defects(t, **opts):
        return inspect_mesh(t, [1] * 3, opts)["errors"]

    assert not defects(tri)
    assert "scale" in defects(tri * 25.4)
    assert "open_edges" in defects(tri[:-1])
    assert "nonmanifold_edges" in defects(np.vstack([tri, tri[:1]]))
    assert "nonpositive_volume" in defects(tri[:, ::-1])
    assert "bed_mm" in defects(tri, bed_mm=[1, 1, 0.5])
    assert "min_wall_mm" in defects(tri, min_wall_mm=1.1)
    assert "triangle_crossing" in defects(np.vstack([tri, tri + [0.3, 0.4, 0.5]]))
    assert "min_gap_mm" in defects(np.vstack([tri, tri + [1.1, 0, 0]]), min_gap_mm=0.2)
    tri[0] = tri[0, ::-1]
    assert "flipped_edges" in defects(tri)


def test_profile_rejects_unknown_and_nonpositive():
    for opts in (
        dict(bed_mm=[1, 2]),
        dict(min_gap_mm=0),
        dict(min_wall_mm=float("inf")),
        dict(inches=True),
    ):
        with pytest.raises(ValueError):
            profile(opts)


def test_3mf_placement(tmp_path):
    from zipfile import ZipFile

    p = tmp_path / "a.3mf"
    with ZipFile(p, "w") as z:
        z.writestr(
            "3D/model.model",
            """<model unit="inch"><resources><object id="1"><mesh>
        <vertices><vertex x="0" y="0" z="0"/><vertex x="1" y="0" z="0"/><vertex x="0" y="1" z="0"/></vertices>
        <triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh></object></resources>
        <build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 2 0 0"/></build></model>""",
        )
    points, unit = read_mesh(p)
    assert unit == "inch" and np.allclose(points[0, 1], [76.2, 0, 0])


def test_every_triangle_and_coplanar_overlap():
    tri = cube()
    repeated = np.concatenate([tri + [i * 2, 0, 0] for i in range(64)])
    out = inspect_mesh(repeated, [127, 1, 1], dict(min_wall_mm=0.5, min_gap_mm=0.5))
    assert out["sampled_faces"] == 768 and out["verdict"] == "pass"
    overlap = inspect_mesh(
        np.concatenate([tri, tri + [0.25, 0.5, 0]]), [1.25, 1.5, 1], {}
    )
    assert "coplanar_overlap" in overlap["errors"]
