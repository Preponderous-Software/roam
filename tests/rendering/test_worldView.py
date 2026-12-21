import pytest

from rendering.worldView import (
    ActorView,
    CameraHint,
    LightView,
    RoomView,
    WorldView,
)

# Distinct sentinel values, so a getter returning the wrong field cannot pass.


def _roomView(backgroundColor=(11, 12, 13), tiles=(("Grass",), ("Stone", "Torch"))):
    return RoomView(3, -4, -1, "jungle", "cave", backgroundColor, 17, tiles)


def _actorView(room=(5, 6, 0)):
    return ActorView("id-42", "Chicken", room, 2, 7, 3, "assets/chicken.png")


def _lightView(room=(8, 9, -2)):
    return LightView(room, 1, 4, 6, "Campfire")


def _cameraHint(focusRoom=(1, 2, 0), focusTile=(3, 4)):
    return CameraHint(True, focusRoom, focusTile, 2)


def _worldView(rooms=None, actors=None, lights=None, classImages=None):
    return WorldView(
        tick=1234,
        gridSize=16,
        dayNightEnabled=True,
        cycleLengthTicks=7200,
        overlayOpacity=88,
        phase="dusk",
        player="player-actor",
        rooms=rooms if rooms is not None else ["room-a", "room-b"],
        actors=actors if actors is not None else ["actor-a"],
        lights=lights if lights is not None else ["light-a", "light-b", "light-c"],
        cameraHint="camera-hint",
        classImages=(
            classImages
            if classImages is not None
            else [("Grass", "assets/grass.png"), ("Stone", "assets/stone.png")]
        ),
    )


def _allViews():
    return [_roomView(), _actorView(), _lightView(), _cameraHint(), _worldView()]


# --- RoomView ---------------------------------------------------------------


def test_room_view_getters_return_constructor_values():
    roomView = _roomView()

    assert roomView.getX() == 3
    assert roomView.getY() == -4
    assert roomView.getZ() == -1
    assert roomView.getBiome() == "jungle"
    assert roomView.getRoomType() == "cave"
    assert roomView.getBackgroundColor() == (11, 12, 13)
    assert roomView.getRevision() == 17
    assert roomView.getTiles() == (("Grass",), ("Stone", "Torch"))


def test_room_view_key_is_x_y_z():
    assert _roomView().getKey() == (3, -4, -1)


def test_room_view_background_color_list_becomes_tuple_copy():
    color = [200, 100, 50]

    roomView = _roomView(backgroundColor=color)
    color[0] = 0

    assert roomView.getBackgroundColor() == (200, 100, 50)
    assert isinstance(roomView.getBackgroundColor(), tuple)


def test_room_view_keeps_tiles_object_as_given():
    # Current behaviour: tiles are stored as passed, not copied. The builder
    # is responsible for passing tuples.
    tiles = [("Grass",)]

    roomView = _roomView(tiles=tiles)

    assert roomView.getTiles() is tiles


# --- ActorView --------------------------------------------------------------


def test_actor_view_getters_return_constructor_values():
    actorView = _actorView()

    assert actorView.getEntityId() == "id-42"
    assert actorView.getEntityClass() == "Chicken"
    assert actorView.getRoom() == (5, 6, 0)
    assert actorView.getTileX() == 2
    assert actorView.getTileY() == 7
    assert actorView.getDirection() == 3
    assert actorView.getSpriteKey() == "assets/chicken.png"


def test_actor_view_room_list_becomes_tuple_copy():
    room = [5, 6, 0]

    actorView = _actorView(room=room)
    room.append(99)

    assert actorView.getRoom() == (5, 6, 0)


# --- LightView --------------------------------------------------------------


def test_light_view_getters_return_constructor_values():
    lightView = _lightView()

    assert lightView.getRoom() == (8, 9, -2)
    assert lightView.getTileX() == 1
    assert lightView.getTileY() == 4
    assert lightView.getRadiusTiles() == 6
    assert lightView.getEntityClass() == "Campfire"


def test_light_view_room_list_becomes_tuple_copy():
    room = [8, 9, -2]

    lightView = _lightView(room=room)
    room[2] = 0

    assert lightView.getRoom() == (8, 9, -2)


# --- CameraHint -------------------------------------------------------------


def test_camera_hint_getters_return_constructor_values():
    cameraHint = _cameraHint()

    assert cameraHint.getFollowPlayer() is True
    assert cameraHint.getFocusRoom() == (1, 2, 0)
    assert cameraHint.getFocusTile() == (3, 4)
    assert cameraHint.getVisibleRadiusRooms() == 2


def test_camera_hint_focus_lists_become_tuple_copies():
    focusRoom = [1, 2, 0]
    focusTile = [3, 4]

    cameraHint = _cameraHint(focusRoom=focusRoom, focusTile=focusTile)
    focusRoom[0] = 9
    focusTile[1] = 9

    assert cameraHint.getFocusRoom() == (1, 2, 0)
    assert cameraHint.getFocusTile() == (3, 4)


# --- WorldView --------------------------------------------------------------


def test_world_view_getters_return_constructor_values():
    worldView = _worldView()

    assert worldView.getTick() == 1234
    assert worldView.getGridSize() == 16
    assert worldView.isDayNightEnabled() is True
    assert worldView.getCycleLengthTicks() == 7200
    assert worldView.getOverlayOpacity() == 88
    assert worldView.getPhase() == "dusk"
    assert worldView.getPlayer() == "player-actor"
    assert worldView.getRooms() == ("room-a", "room-b")
    assert worldView.getActors() == ("actor-a",)
    assert worldView.getLights() == ("light-a", "light-b", "light-c")
    assert worldView.getCameraHint() == "camera-hint"
    assert worldView.getClassImages() == (
        ("Grass", "assets/grass.png"),
        ("Stone", "assets/stone.png"),
    )


def test_world_view_sequences_become_tuple_copies():
    rooms, actors, lights = ["r"], ["a"], ["l"]
    classImages = [("Grass", "assets/grass.png")]

    worldView = _worldView(
        rooms=rooms, actors=actors, lights=lights, classImages=classImages
    )
    rooms.append("x")
    actors.clear()
    lights[0] = "changed"
    classImages.append(("Stone", "assets/stone.png"))

    assert worldView.getRooms() == ("r",)
    assert worldView.getActors() == ("a",)
    assert worldView.getLights() == ("l",)
    assert worldView.getClassImages() == (("Grass", "assets/grass.png"),)
    for value in (
        worldView.getRooms(),
        worldView.getActors(),
        worldView.getLights(),
        worldView.getClassImages(),
    ):
        assert isinstance(value, tuple)


def test_world_view_accepts_generators_for_sequences():
    worldView = _worldView(
        rooms=(name for name in ["r1", "r2"]),
        actors=iter([]),
        lights=iter(["l1"]),
        classImages=iter([]),
    )

    assert worldView.getRooms() == ("r1", "r2")
    assert worldView.getActors() == ()
    assert worldView.getLights() == ("l1",)
    assert worldView.getClassImages() == ()


def test_world_view_requires_every_argument():
    with pytest.raises(TypeError):
        WorldView(1, 16, True, 7200, 0, "day", None, [], [], [], None)


# --- immutability, shared by every view type --------------------------------


@pytest.mark.parametrize("view", _allViews(), ids=lambda v: type(v).__name__)
def test_existing_attribute_cannot_be_reassigned(view):
    name = type(view).__slots__[0]
    before = getattr(view, name)

    with pytest.raises(AttributeError) as error:
        setattr(view, name, "changed")

    assert str(error.value) == type(view).__name__ + " is immutable"
    assert getattr(view, name) == before


@pytest.mark.parametrize("view", _allViews(), ids=lambda v: type(v).__name__)
def test_new_attribute_cannot_be_added(view):
    with pytest.raises(AttributeError) as error:
        view.extra = 1

    assert str(error.value) == type(view).__name__ + " is immutable"
    assert not hasattr(view, "extra")


@pytest.mark.parametrize("view", _allViews(), ids=lambda v: type(v).__name__)
def test_attribute_cannot_be_deleted(view):
    name = type(view).__slots__[0]

    with pytest.raises(AttributeError) as error:
        delattr(view, name)

    assert str(error.value) == type(view).__name__ + " is immutable"
    assert hasattr(view, name)


@pytest.mark.parametrize("view", _allViews(), ids=lambda v: type(v).__name__)
def test_view_has_no_instance_dict(view):
    # __slots__ all the way down, so state cannot hide outside the slots.
    assert not hasattr(view, "__dict__")


@pytest.mark.parametrize(
    "viewType", [RoomView, ActorView, LightView, CameraHint, WorldView]
)
def test_view_types_expose_getters_not_properties(viewType):
    for name, member in vars(viewType).items():
        assert not isinstance(member, property), name
    publicMethods = [
        name
        for name, member in vars(viewType).items()
        if callable(member) and not name.startswith("_")
    ]
    assert publicMethods
    for name in publicMethods:
        assert name.startswith("get") or name.startswith("is"), name


def test_views_compare_by_identity():
    # No __eq__ is defined, so two views with the same values are not equal.
    assert _roomView() != _roomView()
    roomView = _roomView()
    assert roomView == roomView
