from pathlib import Path
from tempfile import TemporaryDirectory


def check_mates(call):
    for angle in (False, True):
        _check_assembly(call, angle)
        assert call("list_open_documents", full=True)["count"] == 0


def _check_assembly(call, angle):
    assert call("list_open_documents", full=True)["count"] == 0
    with TemporaryDirectory(prefix="alchemist-mates-") as folder:
        plate = Path(folder) / "slider.SLDPRT"
        target = plate.with_name("guide.SLDASM")
        part = call("open_new_part")["document"]
        asm = None
        try:
            call("create_sketch", plane="Front Plane")
            call("add_sketch_entity", entity_type="rectangle", x2=30, y2=20)
            call("define_sketch")
            call("extrude_feature", depth=5)
            part = call("save_document", file_path=str(plate))["document"]
            asm = call("open_new_assembly")["document"]
            base = call("insert_component", file_path=str(plate), fixed=True)
            slide = call("insert_component", file_path=str(plate), x=50)
            a, b = base["features"][0], slide["features"][0]
            if angle:
                mate = call(
                    "add_mate",
                    mate_type="angle",
                    a_component=a,
                    b_component=b,
                    a_index=0,
                    b_index=1,
                    value=65,
                )
                asm = call("save_document", file_path=str(target))["document"]
                initial = call("list_mates")
                trial = call("edit_mate", mate=mate["mate"], value_deg=40, probe=True)
                assert trial["value_deg"] == 40 and trial["moved"] == [b]
                assert trial["verdict"] == "review" and not trial["errors"]
                assert call("list_mates") == initial
                return

            # Two coincident faces leave one translation, controlled by the distance.
            for i in (0, 4, 1):
                mate = call(
                    "add_mate",
                    mate_type="distance" if i == 1 else "coincident",
                    a_component=a,
                    b_component=b,
                    a_index=i,
                    b_index=i,
                    alignment="aligned",
                    value=50 if i == 1 else 0,
                )
            asm = call("save_document", file_path=str(target))["document"]
            name = mate["mate"]
            call(
                "edit_mate",
                mate=name,
                value_mm=60,
                delete=True,
                probe=True,
                error="BAD_PARAMETER",
            )
            call(
                "edit_mate", mate=name, value_deg=45, probe=True, error="BAD_PARAMETER"
            )
            files = target.read_bytes(), plate.read_bytes()
            status = call("constraint_status")
            initial = call("list_mates")
            positions = call("analyze_assembly", analysis_type="components")
            docs = call("list_open_documents", full=True)
            assert status["summary"] == {"fixed": 1, "fully_defined": 1}
            assert initial["with_errors"] == 0
            for change in (dict(value_mm=75), dict(suppressed=True), dict(value_mm=35)):
                trial = call("edit_mate", mate=name, probe=True, **change)
                assert trial["probe"] and not trial["errors"]
                if "value_mm" in change:
                    assert trial["verdict"] == "pass" and trial["moved"] == [b]
                    assert trial["value_mm"] == change["value_mm"]
                else:
                    assert trial["suppressed"] and trial["verdict"] == "review"
                    assert b + ": under_defined" in trial["warnings"]
                assert call("list_mates") == initial
                assert call("constraint_status") == status
                assert call("analyze_assembly", analysis_type="components") == positions
                assert files == (target.read_bytes(), plate.read_bytes())
                assert call("list_open_documents", full=True) == docs
            assert call("edit_mate", mate=name, suppressed=True)["suppressed"]
            call(
                "edit_mate", mate=name, suppressed=False, probe=True, error="SAVE_FIRST"
            )
            call(
                "add_mate",
                mate_type="distance",
                a_component=a,
                b_component=b,
                a_index=1,
                b_index=1,
                alignment="aligned",
                value=35,
            )
            call("save_document")
            initial = call("list_mates")
            files = target.read_bytes(), plate.read_bytes()
            conflict = call("edit_mate", mate=name, suppressed=False, probe=True)
            assert (
                conflict["verdict"] == "fail"
                and b + ": over_defined" in conflict["errors"]
            )
            assert files == (target.read_bytes(), plate.read_bytes())
            assert call("list_mates") == initial
        finally:
            if asm:
                call("close_document", titles=[asm], include_modified=True)
            call("close_document", titles=[part], include_modified=True)
    assert call("list_open_documents", full=True)["count"] == 0
