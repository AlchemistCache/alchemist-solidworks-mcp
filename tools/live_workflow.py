"""Standalone acceptance case for a two-hole sensor plate. No preexisting CAD files."""

from pathlib import Path
from tempfile import TemporaryDirectory
from math import pi


def check_workflow(call):
    for topic, expected in [
        ("design", "define_sketch"),
        ("acceptance", "exact_bores"),
        ("printing", "print_profile"),
        ("motion", "collision_steps"),
    ]:
        assert expected in call("tool_help", topic=topic)

    with TemporaryDirectory() as folder:
        call("execute_batch", steps=[
            {"tool": "open_new_part"},
            {"tool": "extrude_feature", "args": {"depht": 3}},
        ], error="BAD_PARAMETER")
        assert call("list_open_documents", full=True)["count"] == 0
        part = call("open_new_part")["document"]
        try:
            call("create_sketch", plane="Front Plane")
            call("add_sketch_entity", entity_type="rectangle", x2=64, y2=24)
            for x in (8, 56):
                call("add_sketch_entity", entity_type="circle", cx=x, cy=12, radius=2)
            defined = call("define_sketch")
            assert defined["status"] == "fully_defined" and defined["max_shift_mm"] == 0
            boss = call("extrude_feature", depth=3, sketch_mode="strict")["created"][0]
            targets = dict(
                size_mm=[64, 24, 3],
                bodies=1,
                volume_mm3=(64 * 24 - 8 * pi) * 3,
                volume_tolerance_mm3=0.05,
                holes_xy_mm=[[8, 12, 4, 3], [56, 12, 4, 3]],
                exact_bores=True,
            )
            report = call("validate_model", images="section", **targets)
            assert report["verdict"] == "pass" and report["views"][0]["section"]
            path = Path(folder) / "plate.SLDPRT"
            check = {"tool": "validate_model", "args": dict(targets, images="none"),
                     "expect": {"verdict": "pass"}}
            save = {"tool": "save_document", "args": {"file_path": str(path), "strict": True}}
            check["args"]["size_mm"] = [64, 24, 4]
            blocked = call("execute_batch", steps=[check, save], report="summary")
            assert blocked["verdicts"] == [{"step": 0, "verdict": "fail"}]
            assert "BATCH_EXPECT" in blocked["failed"][0]["error"] and not path.exists()
            check["args"]["size_mm"] = targets["size_mm"]
            result = call("execute_batch", steps=[check, save], report="summary")
            if path.exists():
                part = path.name
            assert result["ok"] == 2 and result["verdicts"][0]["verdict"] == "pass", result
            part = result["saved"][0]
            saved = path.read_bytes()
            trial = call("modify_dimension", name="D1@" + boss, value=4, probe=True)
            assert trial["verdict"] == "pass" and trial["effective"] == 4
            assert path.read_bytes() == saved
            exported = call(
                "export_document",
                file_path=str(path.with_suffix(".stl")),
                formats=["STL", "3MF"],
                print_profile={
                    "min_wall_mm": 1,
                    "min_gap_mm": 1,
                    "bed_mm": [80, 40, 10],
                },
            )
            checks = exported["print_checks"]
            assert len(checks) == 2 and all(
                c["verdict"] == "pass" for c in checks.values()
            ), checks
        finally:
            call("close_document", titles=[part], include_modified=True)
