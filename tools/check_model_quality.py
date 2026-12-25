"""Live MCP regression. Run with the project venv and an idle, empty SolidWorks instance."""

import json
import os
from pathlib import Path
import tempfile
import subprocess
import sys

if not __debug__:
    raise RuntimeError("Run with assertions enabled")
server = Path(__file__).resolve().parents[1] / "adapters/claude/server.py"
p = subprocess.Popen(
    [sys.executable, str(server)],
    env={
        **os.environ,
        "SWMCP_TOOLS": "all",
        "SWMCP_USAGE_LOG": "off",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    },
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    text=True,
    encoding="utf8",
)


def rpc(i, method, **kw):
    d = dict(jsonrpc="2.0", method=method, params=kw)
    if i:
        d["id"] = i
    print(json.dumps(d), file=p.stdin, flush=True)
    while i:
        r = json.loads(p.stdout.readline())
        if r.get("id") == i:
            if "error" in r:
                raise RuntimeError(r["error"])
            return r["result"]


seq = 2


def call(name, /, error=False, **args):
    global seq
    seq += 1
    r = rpc(seq, "tools/call", name=name, arguments=args)
    s = r["content"][0]["text"]
    print(
        name,
        s[:1200] if name == "validate_model" else s[:210],
        len(r["content"]) - 1,
        flush=True,
    )
    assert bool(r.get("isError")) == bool(error), s
    if name == "validate_model" and args.get("images", "final") == "final":
        assert sum(item["type"] == "image" for item in r["content"]) == 4
    if error:
        assert (error if isinstance(error, str) else "SKETCH_NOT_DEFINED") in s, s
        return
    return s if name == "tool_help" else json.loads(s)


try:
    rpc(
        1,
        "initialize",
        protocolVersion="2025-11-25",
        capabilities={},
        clientInfo=dict(name="alchemist-check", version="1"),
    )
    rpc(None, "notifications/initialized")
    assert call("ensure_ready")["ready"]
    assert call("list_open_documents")["count"] == 0
    if "--workflow" in sys.argv:
        from live_workflow import check_workflow

        check_workflow(call)
        sys.exit(0)
    if "--sheets" in sys.argv:
        from live_sheets import check_sheets

        check_sheets(call)
        sys.exit(0)
    if "--print" in sys.argv:
        from live_print import check_print

        check_print(
            call,
            Path(os.environ["ProgramFiles"]) / "OrcaSlicer/orca-slicer.exe"
            if "--orca" in sys.argv
            else None,
        )
        sys.exit(0)
    if "--members" in sys.argv:
        from live_members import check_members

        check_members(call)
        sys.exit(0)
    if "--motion" in sys.argv:
        from live_motion import check_motion

        check_motion(call, flexible="--flexible" in sys.argv)
        sys.exit(0)
    if "--mates" in sys.argv:
        from live_mates import check_mates

        check_mates(call)
        sys.exit(0)
    if "--dimensions" in sys.argv:
        from live_dimensions import check_dimensions

        check_dimensions(call)
        sys.exit(0)
    part = call("open_new_part")["document"]
    try:
        call("create_sketch", plane="Front Plane")
        call("add_sketch_entity", entity_type="line", x1=0, y1=0, x2=30, y2=0)
        call("add_sketch_entity", entity_type="line", x1=30, y1=0, x2=30, y2=15)
        args = dict(
            feature_type="base_flange",
            thickness=1.5,
            bend_radius=2,
            depth=45,
            sketch_mode="strict",
        )
        call("sheet_metal_feature", error=True, **args)
        defined = call("define_sketch")
        assert (
            defined["status"] == "fully_defined"
            and defined["max_shift_mm"] == 0
            and defined["dimensions_added"] >= 2
        )
        call("sheet_metal_feature", **args)
        assert call("validate_model", sheet_mm=1.5, images="iso")["verdict"] == "pass"
        assert call("analyze_model", analysis_type="bbox")["size_mm"] == [
            31.5,
            16.5,
            45,
        ]
        with tempfile.TemporaryDirectory() as folder:
            call(
                "save_document",
                file_path=str(Path(folder) / "angle.SLDPRT"),
                strict=True,
                copy_only=True,
            )
    finally:
        call("close_document", titles=[part], include_modified=True)
    part = call("open_new_part")["document"]
    try:
        call("create_sketch", plane="Front Plane")
        call("add_sketch_entity", entity_type="rectangle", x2=30, y2=20)
        call("extrude_feature", error=True, depth=5)
        call("extrude_feature", error=True, depth=5, sketch_mode="strict")
        defined = call("define_sketch")
        assert defined["status"] == "fully_defined" and defined["max_shift_mm"] == 0
        out = call("extrude_feature", depth=5, sketch_mode="strict")
        call("analyze_model", analysis_type="geometry")
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "accepted.SLDPRT"
            call("save_document", file_path=str(target), strict=True, copy_only=True)
            assert target.stat().st_size > 0
        selected = call("get_selection")
        good = call(
            "validate_model",
            size_mm=[30, 20, 5],
            volume_mm3=3000,
            dimensions_mm={"D1@" + out["created"][0]: 5},
        )
        assert len(good["views"]) == 4 and all(
            Path(v["image"]).is_file() for v in good["views"]
        )
        assert selected == call("get_selection")
        bad = call("validate_model", size_mm=[30, 22, 5], images="none")
        assert good["verdict"] == "pass" and bad["verdict"] == "fail"
    finally:
        assert (
            call("close_document", titles=[part], include_modified=True)["closed_count"]
            == 1
        )
    part = call("open_new_part")["document"]
    try:
        call("create_sketch", plane="Front Plane")
        call("add_sketch_entity", entity_type="rectangle", x2=30, y2=20)
        call("extrude_feature", depth=5, sketch_mode="draft")
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "rejected.SLDPRT"
            call(
                "save_document",
                error=True,
                file_path=str(target),
                strict=True,
                copy_only=True,
            )
            assert not target.exists()
        assert call("validate_model", images="iso")["verdict"] == "fail"
        assert (
            call(
                "validate_model",
                check_sketches=False,
                dimensions_mm={"missing": 10},
                images="none",
            )["verdict"]
            == "incomplete"
        )
    finally:
        assert (
            call("close_document", titles=[part], include_modified=True)["closed_count"]
            == 1
        )
    part = call("open_new_part")["document"]
    try:
        call("create_sketch", plane="Front Plane")
        call("add_sketch_entity", entity_type="circle", cx=15, cy=10, radius=10)
        call("add_sketch_entity", entity_type="circle", cx=12, cy=10, radius=2)
        call("define_sketch")
        call("extrude_feature", depth=5, sketch_mode="strict")
        call("set_part_material", material_name="AISI 1020")
        assert (
            call(
                "validate_model",
                material="AISI 1020",
                holes_xy_mm=[[12, 10, 4]],
                images="none",
            )["verdict"]
            == "pass"
        )
        bad = call(
            "validate_model",
            material="ABS",
            holes_xy_mm=[[14, 10, 4], [15, 10, 20]],
            images="none",
        )
        assert bad["counts"]["fail"] == 3
    finally:
        assert (
            call("close_document", titles=[part], include_modified=True)["closed_count"]
            == 1
        )
    part = call("open_new_part")["document"]
    try:
        call("create_sketch", plane="Front Plane")
        call("add_sketch_entity", entity_type="rectangle", x2=50, y2=30)
        call("sheet_metal_feature", error=True, feature_type="base_flange", thickness=2)
        call("define_sketch")
        call(
            "sheet_metal_feature",
            feature_type="base_flange",
            thickness=2,
            sketch_mode="strict",
        )
        assert call("validate_model", sheet_mm=2, images="none")["verdict"] == "pass"
        assert call("validate_model", sheet_mm=3, images="none")["verdict"] == "fail"
    finally:
        assert (
            call("close_document", titles=[part], include_modified=True)["closed_count"]
            == 1
        )
    part = call("open_new_part")["document"]
    try:
        plane = call(
            "add_reference_geometry",
            type="plane",
            ref_plane_name="Front Plane",
            offset=20,
        )["features"][0]
        a = call("create_sketch", plane="Front Plane")["sketch"]
        call("add_sketch_entity", entity_type="circle", radius=10)
        call("define_sketch")
        b = call("create_sketch", plane=plane)["sketch"]
        call("add_sketch_entity", entity_type="circle", radius=6)
        call("loft", error=True, profile_sketches=[a, b])
        call("define_sketch")
        call("loft", profile_sketches=[a, b], sketch_mode="strict")
    finally:
        assert (
            call("close_document", titles=[part], include_modified=True)["closed_count"]
            == 1
        )
    part = call("open_new_part")["document"]
    try:
        path = call("create_sketch", plane="Top Plane")["sketch"]
        call("add_sketch_entity", entity_type="line", x2=0, y2=25)
        profile = call("create_sketch", plane="Front Plane")["sketch"]
        call("add_sketch_entity", entity_type="circle", radius=3)
        call("define_sketch")
        call("extrude_feature", error=True, feature_type="sweep", path_sketch=path)
        call("define_sketch", sketch_name=path)
        call("edit_sketch", sketch_name=profile)
        call(
            "extrude_feature",
            feature_type="sweep",
            path_sketch=path,
            sketch_mode="strict",
        )
    finally:
        assert (
            call("close_document", titles=[part], include_modified=True)["closed_count"]
            == 1
        )
    part = call("open_new_part")["document"]
    try:
        call("create_sketch", plane="Front Plane")
        call("add_sketch_entity", entity_type="rectangle", x2=30, y2=20)
        call("define_sketch")
        call("extrude_feature", depth=5)
        sk = call("create_sketch", plane="Front Plane")["sketch"]
        call("add_sketch_entity", entity_type="circle", cx=10, cy=10, radius=2)
        call(
            "extrude_feature",
            feature_type="cut",
            through=True,
            direction=[0, 0, 1],
            sketch_mode="draft",
        )
        out = call("sketch_modify", sketch_name=sk, move_points=[[10, 10, 60, 60]])
        assert out["features_with_errors"]
        report = call("validate_model", images="none", check_sketches=False)
        assert report["verdict"] == "fail" and any(
            c["name"].startswith("error@") for c in report["checks"]
        )
    finally:
        assert (
            call("close_document", titles=[part], include_modified=True)["closed_count"]
            == 1
        )
finally:
    p.stdin.close()
    p.wait(timeout=12)
