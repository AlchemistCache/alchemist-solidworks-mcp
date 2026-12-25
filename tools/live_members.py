from pathlib import Path
from tempfile import TemporaryDirectory


def check_members(call):
    assert call("list_open_documents", full=True)["count"] == 0
    with TemporaryDirectory(prefix="alchemist-mates-") as folder:
        plate = Path(folder) / "slider.SLDPRT"
        target = plate.with_name("guide.SLDASM")
        part = call("open_new_part")["document"]
        asm = outer = None
        try:
            call("create_sketch", plane="Front Plane")
            call("add_sketch_entity", entity_type="rectangle", x2=30, y2=20)
            call("define_sketch")
            call("extrude_feature", depth=5)
            part = call("save_document", file_path=str(plate))["document"]
            tree = call("analyze_model", analysis_type="features")
            width = next(
                d["name"]
                for f in tree["features"]
                for d in f.get("dimensions", [])
                if d.get("value_mm") == 30
            )
            block = plate.with_name("block.SLDPRT")
            call("save_document", file_path=str(block), copy_only=True)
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
            asm = call("save_document", file_path=str(target))["document"]
            name = mate["mate"]
            outer = call("open_new_assembly")["document"]
            guide = call("insert_component", file_path=str(target), fixed=True)[
                "features"
            ][0]
            blockname = call(
                "insert_component", file_path=str(block), x=-40, fixed=True
            )["features"][0]
            outer = call(
                "save_document", file_path=str(plate.with_name("parent.SLDASM"))
            )["document"]
            paths = [plate, block, target, plate.with_name("parent.SLDASM")]
            files = [p.read_bytes() for p in paths]
            docs = call("list_open_documents", full=True)
            positions = call("list_components")
            nested = guide + "/" + a
            call(
                "modify_dimension",
                name=nested + "::" + width,
                value=35,
                probe=True,
                error="SHARED_COMPONENT",
            )
            trial = call(
                "modify_dimension", name=nested + "[*]::" + width, value=35, probe=True
            )
            assert trial["effective"] == 35 and trial["verdict"] == "pass"
            assert set(trial["affected"]) == {nested, guide + "/" + b}
            assert (
                call("list_open_documents", full=True) == docs
                and call("list_components") == positions
            )
            for value, expected in [(75, "pass"), (10, "fail")]:
                result = call(
                    "edit_mate", mate=guide + "::" + name, value_mm=value, probe=True
                )
                print("MEMBER", result)
                assert result["verdict"] == expected and result["value_mm"] == value
                if expected == "fail":
                    assert result["collision_checks"][0]["new_or_worse"] == 1
                assert call("list_open_documents", full=True) == docs
                assert call("list_components") == positions
            for value, expected in [(35, "pass"), (55, "fail")]:
                result = call(
                    "modify_dimension",
                    name=blockname + "::" + width,
                    value=value,
                    probe=True,
                )
                print("PART", result)
                assert result["verdict"] == expected and result["effective"] == value
                if expected == "fail":
                    assert result["collision_checks"][0]["new_or_worse"] == 1
                assert call("list_open_documents", full=True) == docs
                assert call("list_components") == positions
            assert [p.read_bytes() for p in paths] == files
            image = call("view_image", focus=[guide, blockname], isolate=True, size=480)
            print("FOCUS", image, flush=True)
        finally:
            for title in (outer, asm, part):
                if title:
                    call("close_document", titles=[title], include_modified=True)
