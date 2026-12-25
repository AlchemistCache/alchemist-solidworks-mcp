"""Acceptance checks for a single part. All lengths are in millimetres."""
import math


def report(features, actual_size, actual_bodies, actual_volume, *, size_mm, bodies,
           volume_mm3, tolerance_mm, volume_tolerance_mm3, dimensions_mm, check_sketches,
           flags_checked=True, material="", actual_material=None, sheet_mm=None, holes=(), faces=(), exact_bores=False):
    checks = []

    def check(name, actual, expected, tolerance=None):
        if actual is None or (isinstance(actual, float) and not math.isfinite(actual)):
            status = "unchecked"
            actual = None
        else:
            matches = actual == expected if tolerance is None else math.isclose(
                actual, expected, abs_tol=tolerance, rel_tol=0)
            status = "pass" if matches else "fail"
        checks.append(dict(name=name, actual=actual, expected=expected, tolerance=tolerance, status=status))

    check("solid_bodies", actual_bodies, bodies)
    for i, target in enumerate(size_mm):
        check("size_" + "xyz"[i] + "_mm", actual_size[i] if len(actual_size) == 3 else None, target, tolerance_mm)
    if volume_mm3 is not None:
        check("volume_mm3", actual_volume, volume_mm3, volume_tolerance_mm3)
    active = [f for f in features if not f.get("suppressed")]
    errors = [f for f in active if "feature_error" in f]
    if not flags_checked:
        check("feature_errors", None, 0)
    elif errors:
        for f in errors:
            code = f["feature_error"]
            check("error@" + f["name"], None if code == "unknown" else code, "none")
    else:
        check("feature_errors", 0, 0)
    if material:
        check("material", actual_material, material)
    if sheet_mm is not None:
        bases = [f for f in active if "base_flange" in f]
        if not bases:
            check("base_flange_mm", None, sheet_mm, tolerance_mm)
        for f in bases:
            check("thickness@" + f["name"], f["base_flange"].get("thickness"), sheet_mm, tolerance_mm)
    if holes or exact_bores:
        bores = [[*f["origin"][:2], 2 * f["radius"], f.get("axial_span_mm")] for f in faces
                 if f.get("bore") and math.hypot(*f["axis"][:2]) < 1e-6]
        if exact_bores:
            check("z_bore_walls", len(bores) if flags_checked else None, len(holes))
        for i, target in enumerate(holes):
            # Match each wall at most once. Ambiguous matches cannot prove a requirement.
            matches = [b for b in bores if math.dist(b[:2], target[:2]) <= tolerance_mm
                       and abs(b[2] - target[2]) <= tolerance_mm]
            if len(target) == 4 and len(matches) > 1:
                matches = [b for b in matches if b[3] is None or abs(b[3] - target[3]) <= tolerance_mm]
            name = f"bore_{i + 1}_xy_d_mm"
            if len(matches) == 1:
                bores.remove(matches[0])
                checks.append(dict(name=name, actual=matches[0][:3], expected=target[:3], tolerance=tolerance_mm, status="pass"))
                if len(target) == 4:
                    check(f"bore_{i + 1}_span_mm", matches[0][3], target[3], tolerance_mm)
            else:
                checks.append(dict(name=name, actual=matches or sorted(bores, key=lambda b: math.dist(b[:3], target[:3]))[:1],
                                   expected=target, tolerance=tolerance_mm,
                                   status="unchecked" if matches or not flags_checked else "fail"))
    dimensions = {d["name"]: d.get("value_mm") for f in active for d in f.get("dimensions", []) if "name" in d}
    for name, target in dimensions_mm.items():
        check(name, dimensions.get(name), target, tolerance_mm)
    sketches = [f for f in active if not f.get("empty_sketch")
                and ("sketch" in f or f.get("type") in ("ProfileFeature", "3DProfileFeature"))]
    if check_sketches:
        if not sketches:
            check("sketches", None, "fully_defined")
        for f in sketches:
            state = (f.get("sketch") or {}).get("constraint_status")
            check(f["name"], None if state == "unknown" else state, "fully_defined")
    counts = {s: sum(row["status"] == s for row in checks) for s in ("pass", "fail", "unchecked")}
    verdict = "fail" if counts["fail"] else "incomplete" if counts["unchecked"] else "pass"
    warnings = {f["name"]: f["feature_warning"] for f in active if "feature_warning" in f}
    return dict(verdict=verdict, warnings=warnings, counts=counts, checks=checks, scope="Listed checks only; inspect images separately.")
