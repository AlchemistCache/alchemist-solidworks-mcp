from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from model_quality import report  # noqa: E402


def check(**kwargs):
    params = dict(features=[{"name": "Sketch1", "sketch": {"constraint_status": "fully_defined"}}],
                  actual_size=[30, 20, 5], size_mm=[30, 20, 5], actual_volume=3000, volume_mm3=3000,
                  tolerance_mm=0.01, volume_tolerance_mm3=0.01, bodies=1, actual_bodies=1,
                  dimensions_mm={}, check_sketches=True)
    return report(**{**params, **kwargs})


def test_size_axes_and_tolerance():
    assert check(actual_size=[30.005, 20, 5])["verdict"] == "pass"
    assert check(actual_size=[20, 30, 5])["counts"]["fail"] == 2
    assert check(actual_volume=3001)["verdict"] == "fail"


def test_unknown_is_incomplete():
    assert check(features=[])["verdict"] == "incomplete"
    assert check(actual_volume=None)["verdict"] == "incomplete"
    assert check(dimensions_mm={"D1@Missing": 5})["verdict"] == "incomplete"
    assert check(features=[{"name": "Sketch1", "type": "ProfileFeature"}])["verdict"] == "incomplete"


def test_failure_outweighs_missing_and_passes():
    free = [{"name": "Sketch1", "sketch": {"constraint_status": "under_defined"}}]
    result = check(features=free, dimensions_mm={"missing": 5})
    assert result["verdict"] == "fail"
    assert result["counts"] == {"pass": 6, "fail": 1, "unchecked": 1}
    assert check(features=free, check_sketches=False)["verdict"] == "pass"



def test_bores_ignore_boss_and_check_position_and_diameter():
    wall = dict(bore=True, origin=[12, 10, 5], axis=[0, 0, -1], radius=2)
    def inspect(*targets, faces=(wall,)):
        return check(holes=targets, faces=faces)["verdict"]
    assert inspect([12, 10, 4]) == "pass"
    assert inspect([14, 10, 4]) == "fail"
    assert inspect([12, 10, 6]) == "fail"
    assert inspect([12, 10, 4], faces=[dict(wall, bore=False)]) == "fail"
    assert inspect([12, 10, 4], faces=[dict(wall, axis=[1, 0, 0])]) == "fail"
    assert inspect([12, 10, 4], [12, 10, 4]) == "fail"
    assert inspect([12, 10, 4], faces=[wall, wall]) == "incomplete"


def test_feature_flags_and_sheet():
    features = [{"name": "base", "base_flange": {"thickness": 2}},
                {"name": "profile", "sketch": {"constraint_status": "fully_defined"}},
                {"name": "bend", "type": "ProfileFeature", "empty_sketch": True}]
    assert check(features=features, sheet_mm=2)["verdict"] == "pass"
    assert check(features=features, sheet_mm=3)["verdict"] == "fail"
    assert check(features=features, material="ABS")["verdict"] == "incomplete"
    assert check(features=features, flags_checked=False)["verdict"] == "incomplete"
    features[0]["feature_warning"] = "notice"
    assert check(features=features)["warnings"] == {"base": "notice"}
    features[0]["feature_error"] = "invalid"
    assert check(features=features)["verdict"] == "fail"
    features[0]["suppressed"] = True
    assert check(features=features)["verdict"] == "pass"


def test_optional_span_and_wall_count():
    wall = dict(bore=True, origin=[12, 10, 5], axis=[0, 0, -1], radius=2)
    opts = dict(holes=[[12, 10, 4, 5]], exact_bores=True)
    assert check(faces=[wall], **opts)["verdict"] == "incomplete"
    assert check(faces=[dict(wall, axial_span_mm=4)], **opts)["verdict"] == "fail"
    assert check(faces=[dict(wall, axial_span_mm=5)], **opts)["verdict"] == "pass"
    assert check(faces=[wall], exact_bores=True)["verdict"] == "fail"
