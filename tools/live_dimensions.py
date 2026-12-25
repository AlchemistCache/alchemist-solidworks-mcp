"""Live dimension checks called from check_model_quality.py on an empty test server."""

from pathlib import Path
from tempfile import TemporaryDirectory


def check_dimensions(call):
    for case in ("linked", "lost", "probe"):
        assert call("list_open_documents", full=True)["count"] == 0
        with TemporaryDirectory(prefix="alchemist-check-") as folder:
            target = Path(folder) / "plate.SLDPRT"
            part = call("open_new_part")["document"]
            drawing = None
            try:
                sketch = call("create_sketch", plane="Front Plane")["sketch"]
                call("add_sketch_entity", entity_type="rectangle", x2=60, y2=30)
                call("define_sketch")
                call("extrude_feature", depth=5)
                if case == "probe":
                    call("create_sketch", plane="Front Plane")
                    call(
                        "add_sketch_entity",
                        entity_type="circle",
                        cx=40,
                        cy=15,
                        radius=3,
                    )
                    call("define_sketch")
                    call(
                        "extrude_feature",
                        feature_type="cut",
                        through=True,
                        direction=[0, 0, 1],
                    )
                part = call("save_document", file_path=str(target))["document"]
                tree = call("analyze_model", analysis_type="features")
                width = next(
                    d["name"]
                    for f in tree["features"]
                    for d in f.get("dimensions", [])
                    if d.get("value_mm") == 60
                )
                if case == "probe":
                    original = target.read_bytes()
                    docs = call("list_open_documents", full=True)
                    for value, verdict in ((50, "pass"), (25, "fail")):
                        trial = call(
                            "modify_dimension", name=width, value=value, probe=True
                        )
                        assert (
                            trial["verdict"] == verdict and trial["effective"] == value
                        )
                        assert bool(trial["feature_errors"]) == (verdict == "fail")
                        current = call("list_open_documents", full=True)
                        assert (
                            current["document"] == docs["document"]
                            and current["count"] == 1
                        )
                        assert not current["documents"][0]["modified"]
                        assert target.read_bytes() == original
                        assert call("analyze_model", analysis_type="bbox")[
                            "size_mm"
                        ] == [60, 30, 5]
                    continue

                drawing = call("create_drawing")["document"]
                call(
                    "add_drawing_view",
                    view_type="front",
                    pos_x=100,
                    pos_y=120,
                    model_path=str(target),
                )
                drawing = call(
                    "save_document", file_path=str(target.with_suffix(".SLDDRW"))
                )["document"]
                if case == "linked":
                    call("auto_dimension_drawing", include_unmarked=True)
                else:
                    call(
                        "add_dimension_between",
                        x1_mm=70,
                        y1_mm=120,
                        x2_mm=130,
                        y2_mm=120,
                        orientation="horizontal",
                    )
                initial = call("check_drawing")
                assert not any(initial["dimension_audit"].values())
                dims = initial["views"][1]["dimensions"]
                dim = next(d for d in dims if d["value_mm"] == 60)
                assert dim["attached"]
                call("activate_document", title=part)
                if case == "linked":
                    call("modify_dimension", name=width, value=75)
                else:
                    call(
                        "sketch_modify",
                        sketch_name=sketch,
                        delete_all=True,
                        keep_construction=False,
                        add_segments=[
                            dict(entity_type="circle", cx=30, cy=15, radius=12)
                        ],
                    )
                call("activate_document", title=drawing)
                updated = call("check_drawing", include_geometry=True)
                by_name = {d["name"]: d for d in updated["views"][1]["dimensions"]}
                if case == "linked":
                    assert not any(updated["dimension_audit"].values())
                    assert by_name[dim["name"]]["value_mm"] == 75
                    assert any(d["value_mm"] == 30 for d in by_name.values())
                else:
                    assert (
                        by_name[dim["name"]]["dangling"]
                        and updated["dimension_audit"]["dangling"] == 1
                    )
            finally:
                if drawing:
                    call("close_document", titles=[drawing], include_modified=True)
                call("close_document", titles=[part], include_modified=True)
    assert call("list_open_documents", full=True)["count"] == 0
