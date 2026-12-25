import os
import pythoncom
import win32com.client
from pathlib import Path
from tempfile import TemporaryDirectory


def dedicated_app():
    ctx = pythoncom.CreateBindCtx(0)
    rot = pythoncom.GetRunningObjectTable()
    pid = (
        (Path(os.environ["LOCALAPPDATA"]) / "SolidWorksMCP/own_sw_pid.txt")
        .read_text()
        .strip()
    )
    m = next(
        m
        for m in rot
        if m.GetDisplayName(ctx, None).lower().endswith("solidworks_pid_" + pid)
    )
    sw = win32com.client.Dispatch(
        rot.GetObject(m).QueryInterface(pythoncom.IID_IDispatch)
    )
    return sw


def check_sheets(call):
    sw = dedicated_app()
    with TemporaryDirectory() as folder:
        target = Path(folder) / "plate.SLDPRT"
        part = call("open_new_part")["document"]
        drawing = None
        try:
            call("create_sketch", plane="Front Plane")
            call("add_sketch_entity", entity_type="rectangle", x2=60, y2=30)
            call("define_sketch")
            call("extrude_feature", depth=5)
            part = call("save_document", file_path=str(target))["document"]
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
            call("auto_dimension_drawing", include_unmarked=True)
            assert call("check_drawing", all_sheets=True)["dimension_count"] == 2
            doc = sw.ActiveDoc
            assert doc.NewSheet3("Test2", 12, 13, 1.0, 1.0, False, "", 0.297, 0.21, "")
            drawing = call("list_open_documents", full=True)["document"]
            call(
                "add_drawing_view",
                view_type="front",
                pos_x=100,
                pos_y=120,
                model_path=str(target),
            )
            call(
                "add_dimension_between",
                x1_mm=70,
                y1_mm=120,
                x2_mm=130,
                y2_mm=120,
                orientation="horizontal",
            )
            audit = call("check_drawing", all_sheets=True)
            assert [s["dimension_count"] for s in audit["sheets"]] == [2, 1]
            assert (
                audit["active_sheet"]
                == call("check_drawing")["views"][0]["name"]
                == "Test2"
            )
            for size in (400, 1800):
                image = call("view_image", view="sheet", size=size)
                print("SHEETIMAGE", image, flush=True)
                assert bool(image.get("warning")) == (size == 400)
                assert (image["min_dimension_px_estimate"] < 10) == (size == 400)
                assert image.get("zoomed_to_mm") == [0, 0, 0, 297, 210, 0]
            doc = None
        finally:
            if drawing:
                call("close_document", titles=[drawing], include_modified=True)
            call("close_document", titles=[part], include_modified=True)
