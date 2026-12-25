from pathlib import Path
from tempfile import TemporaryDirectory


def check_print(call):
    part = call("open_new_part")["document"]
    try:
        call("create_sketch", plane="Front Plane")
        call("add_sketch_entity", entity_type="rectangle", x2=30, y2=20)
        call("define_sketch")
        call("extrude_feature", depth=5)
        with TemporaryDirectory() as folder:
            for wall in (4, 6):
                r = call(
                    "export_document",
                    file_path=str(Path(folder) / "box.stl"),
                    formats=["STL", "3MF"],
                    print_profile={"bed_mm": [31, 21, 6], "min_wall_mm": wall},
                )
                reports = r["print_checks"]
                assert len(reports) == 2
                for row in reports.values():
                    assert row["size_mm"] == [30, 20, 5] and row["signed_mm3"] == 3000
                    assert row["errors"] == ([] if wall == 4 else ["min_wall_mm"])
            single = call(
                "export_document",
                file_path=str(Path(folder) / "bed.stl"),
                print_profile={"bed_mm": [25, 20, 5]},
            )
            assert "bed_mm" in next(iter(single["print_checks"].values()))["errors"]
        call("create_sketch", plane="Front Plane")
        call("add_sketch_entity", entity_type="circle", cx=10, cy=10, radius=3)
        call("define_sketch")
        call("extrude_feature", feature_type="cut", through=True, direction=[0, 0, 1])
        ok = call(
            "validate_model",
            holes_xy_mm=[[10, 10, 6, 5]],
            exact_bores=True,
            images="section",
        )
        assert ok["verdict"] == "pass" and ok["views"][0]["section"]
        assert (
            call(
                "validate_model",
                holes_xy_mm=[[10, 10, 6, 4]],
                exact_bores=True,
                images="none",
            )["verdict"]
            == "fail"
        )
        assert (
            call("validate_model", exact_bores=True, images="none")["verdict"] == "fail"
        )
        with TemporaryDirectory() as folder:
            for limit in [5, 7]:
                result = call(
                    "export_document",
                    file_path=str(Path(folder) / "bore.3mf"),
                    print_profile={"min_gap_mm": limit},
                )
                check = next(iter(result["print_checks"].values()))
                print("BORE", check)
                assert ("min_gap_mm" in check["errors"]) == (limit == 7)
    finally:
        call("close_document", titles=[part], include_modified=True)
