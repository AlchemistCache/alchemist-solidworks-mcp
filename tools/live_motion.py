from pathlib import Path
from tempfile import TemporaryDirectory


def check_motion(call, flexible=False):
    assert call("list_open_documents", full=True)["count"] == 0
    with TemporaryDirectory(prefix="alchemist-mates-") as folder:
        plate = Path(folder) / "slider.SLDPRT"
        target = plate.with_name("guide.SLDASM")
        part = call("open_new_part")["document"]
        asm = sub = None
        try:
            call("create_sketch", plane="Front Plane")
            call("add_sketch_entity", entity_type="rectangle", x2=30, y2=20)
            call("define_sketch")
            call("extrude_feature", depth=5)
            part = call("save_document", file_path=str(plate))["document"]
            obstacle = plate.with_name("stop.SLDASM")
            sub = call("open_new_assembly")["document"]
            call("insert_component", file_path=str(plate), fixed=True)
            sub = call("save_document", file_path=str(obstacle))["document"]
            asm = call("open_new_assembly")["document"]
            base = call("insert_component", file_path=str(plate), fixed=True)
            slide = call("insert_component", file_path=str(plate), x=50)
            a, b = base["features"][0], slide["features"][0]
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
            y = mate["b_transform"][10]
            stop = call(
                "insert_component", file_path=str(obstacle), y=y * 1.8, fixed=True
            )
            if flexible:
                import pythoncom
                import win32com.client
                from live_sheets import dedicated_app

                doc = dedicated_app().ActiveDoc
                occurrence = doc.GetComponentByName(stop["features"][0])
                assert occurrence.Select4(
                    False, win32com.client.VARIANT(pythoncom.VT_DISPATCH, None), False
                )
                assert doc.CompConfigProperties6(
                    2, 1, 1, True, occurrence.ReferencedConfiguration, False, False, 0
                )
                doc.ClearSelection2(True)
                assert occurrence.Solving == 1
                occurrence = doc = None
            asm = call("save_document", file_path=str(target))["document"]
            name = mate["mate"]
            paths = (plate, obstacle, target)
            files = [p.read_bytes() for p in paths]
            docs = call("list_open_documents", full=True)
            positions = call("list_components")
            initial = call("list_mates")
            call(
                "edit_mate",
                mate=name,
                value_mm=80,
                collision_steps=1,
                error="requires probe",
            )
            call(
                "edit_mate",
                mate=name,
                value_mm=80,
                probe=True,
                collision_steps=11,
                error="BAD_PARAMETER",
            )
            for value, steps in [(60, 1), (70, 1), (80, 1), (130, 2)]:
                trial = call(
                    "edit_mate",
                    mate=name,
                    value_mm=value,
                    probe=True,
                    collision_steps=steps,
                )
                if flexible:
                    assert trial["flexible"] == stop["features"]
                checks = trial["collision_checks"]
                assert trial["baseline_pairs"] == 0 and len(checks) == steps
                if value <= 70:
                    assert trial["verdict"] == "pass" and not checks[0]["pairs"]
                else:
                    assert trial["verdict"] == "fail"
                    hit = checks[0]["collisions"][0]
                    assert b in hit["components"]
                    assert any(
                        c.startswith(stop["features"][0] + "/")
                        for c in hit["components"]
                    )
                    assert (
                        abs(hit["volume_mm3"] - (1500 if steps == 1 else 3000)) < 1e-6
                    )
                    if steps == 2:
                        assert checks[0]["value_mm"] == 90 and checks[1]["pairs"] == 0
                assert call("list_mates") == initial
                assert call("list_components") == positions
                assert call("list_open_documents", full=True) == docs
                assert files == [p.read_bytes() for p in paths]

            crossing = call(
                "edit_mate", mate=name, value_mm=160, probe=True, collision_steps=1
            )
            check = crossing["collision_checks"][0]
            assert check["pairs"] == 0 and crossing["verdict"] == "fail"
            assert abs(check["between"][0]["value_mm"] - 90) < 1e-4
            assert abs(check["between"][0]["collisions"][0]["volume_mm3"] - 3000) < 0.01
            assert files == [p.read_bytes() for p in paths]
            # Independently check the predicted volume on the active test assembly.
            call("edit_mate", mate=name, value_mm=80)
            assert call("interference_check")["interferences"][0]["volume_mm3"] == 1500
            call("save_document")
            for value, expected in [(80, "review"), (85, "fail"), (60, "pass")]:
                trial = call(
                    "edit_mate",
                    mate=name,
                    value_mm=value,
                    probe=True,
                    collision_steps=1,
                )
                assert trial["baseline_pairs"] == 1 and trial["verdict"] == expected
        finally:
            for title in (asm, sub, part):
                if title:
                    call("close_document", titles=[title], include_modified=True)
    assert call("list_open_documents", full=True)["count"] == 0
