import json
import shutil
import subprocess
from pathlib import Path

import pytest

# The parts of web/roam3d.js that need no WebGL, run in node: which canopy
# quads are drawn solid or faded, and which world view deltas cannot be drawn
# (#652). The scene itself is covered by tests/integration/test_view3d_controls.js.

REPO = Path(__file__).resolve().parents[2]
TOP, BOTTOM, EAST, WEST, SOUTH, NORTH = range(6)


def _runInNode(expression):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = (
        "globalThis.window = {};\n"
        f"require({json.dumps(str(REPO / 'web' / 'roam3d.js'))});\n"
        "const { splitCanopy, hasUnknownClass } = window.Roam3DScene;\n"
        f"console.log(JSON.stringify({expression}));\n"
    )
    result = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, timeout=20
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _row(length):
    """A west-to-east row of joined canopy tiles at Z = 0."""
    return [
        {
            "X": x,
            "Z": 0,
            "joined": [
                [x + 1, 0] if x + 1 < length else None,
                [x - 1, 0] if x > 0 else None,
                None,
                None,
            ],
        }
        for x in range(length)
    ]


def _split(tiles, isNear):
    result = _runInNode(f"splitCanopy({json.dumps(tiles)}, {isNear})")
    return {
        kind: [(quad // 6, quad % 6) for quad in result[kind]]
        for kind in ("solid", "faded")
    }


def test_canopy_away_from_the_player_is_solid_without_inner_sides():
    split = _split(_row(2), "() => false")

    assert split["faded"] == []
    assert split["solid"] == [
        (0, TOP),
        (0, BOTTOM),
        (0, WEST),
        (0, SOUTH),
        (0, NORTH),
        (1, TOP),
        (1, BOTTOM),
        (1, EAST),
        (1, SOUTH),
        (1, NORTH),
    ]


def test_only_the_near_tiles_of_a_room_fade():
    split = _split(_row(6), "(X, Z) => X <= 2")

    assert {tile for tile, _ in split["faded"]} == {0, 1, 2}
    assert {tile for tile, _ in split["solid"]} == {3, 4, 5}


def test_a_solid_tile_is_closed_where_it_meets_a_faded_one():
    split = _split(_row(4), "(X, Z) => X <= 1")

    assert (2, WEST) in split["solid"]
    assert (1, EAST) not in split["faded"]
    assert (2, EAST) not in split["solid"]
    assert (3, WEST) not in split["solid"]


@pytest.mark.parametrize(
    "tiles, unknown",
    [
        ([[0], [1, 0], []], False),
        ([[0], [1, 2]], True),
        ([[-1]], True),
        ([[None]], True),
    ],
)
def test_a_delta_naming_an_unlisted_class_is_recognised(tiles, unknown):
    message = {"classes": ["Grass", "Leaves"], "rooms": [{"tiles": tiles}]}

    assert _runInNode(f"hasUnknownClass({json.dumps(message)})") is unknown


def test_a_delta_with_no_changed_rooms_has_no_unknown_class():
    assert _runInNode("hasUnknownClass({ classes: [], rooms: [] })") is False


def test_the_page_checks_deltas_for_unknown_classes_before_storing_rooms():
    page = (REPO / "web" / "index.html").read_text(encoding="utf-8")
    body = page[page.index("function onWorldView(") :]

    assert "!d.full && Roam3DScene.hasUnknownClass(d)" in body
    assert body.index("hasUnknownClass(d)") < body.index("v.rooms.set(")
