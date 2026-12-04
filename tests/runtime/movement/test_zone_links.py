"""In-zone links and exits: the files they are read from, and each way a landing is found."""

import math

import pytest

from bartleby.runtime.movement.collision import walkable_triangles
from bartleby.runtime.movement.zone_grid import Grid, pieces
from bartleby.runtime.movement.zone_links import (
    START_EXIT_REACH,
    InteractTemplate,
    Link,
    PlacedObject,
    Volume,
    ZoneNav,
    interact_candidates,
    link_candidates,
    parse_interact_template,
    parse_volumes,
    parse_zone_nav,
    start_exit,
    teleport_volumes,
    zone_exits,
    zone_links,
)
from tests.runtime.movement.zone_fixtures import (
    floor,
    mesh,
    template_bytes,
    triggers_bytes,
    volumes_bytes,
    zone_nav_bytes,
)

ZONE = "Test/T_Street"
TELEPORT = InteractTemplate("Teleporter", "Press X to Teleport")


# --- the files -----------------------------------------------------------------------------


def test_a_volume_with_no_shape_is_a_sphere_of_its_radius():
    [hub] = parse_volumes(volumes_bytes([("TeleportVol_Hub Exit", (-9, -1148, 18), None, 357.7, 0, 0, 0)]))

    assert (hub.name, hub.shape) == ("TeleportVol_Hub Exit", "Sphere")
    assert hub.center == pytest.approx((-9, -1148, 18))
    assert hub.reach == pytest.approx(357.7)
    assert hub.rise == pytest.approx(357.7)


def test_a_volume_with_an_empty_shape_is_a_sphere_too():
    [gate] = parse_volumes(volumes_bytes([("TeleportVol_Teleport", (0, 0, 0), "", 257.6, 0, 0, 0)]))

    assert gate.shape == "Sphere"
    assert gate.reach == pytest.approx(257.6)


def test_a_box_volume_reaches_as_far_as_its_corners_however_it_is_turned():
    [gate] = parse_volumes(volumes_bytes([("Exit_Volume", (0, 0, 0), "Box", 0, 600, 800, 400)]))

    assert gate.shape == "Box"
    assert gate.reach == pytest.approx(500)  # half the 600 by 800 diagonal
    assert gate.rise == pytest.approx(400)


def test_each_volume_keeps_its_own_size():
    rows = [("Gate A", (0, 0, 0), None, 100, 0, 0, 0), ("Gate B", (500, 0, 0), "Sphere", 200, 0, 0, 0)]
    assert [(v.name, v.radius) for v in parse_volumes(volumes_bytes(rows))] == [("Gate A", 100), ("Gate B", 200)]


def test_a_volume_is_a_teleport_when_a_teleporting_trigger_fires_on_entering_it():
    data = triggers_bytes(
        [
            ("Teleport To The Tower", ["Enter_Activator Volume (2)"], True),
            ("UnicornParkPOITrigger", ["Enter_UnicornParkPOI"], False),
            ("Trigger-HideSigil", ["Exit_Gate Volume"], True),
            ("Combat_Music (1)", ["Enter_Combat_Music"], False),
        ]
    )
    assert teleport_volumes(data) == {"Activator Volume (2)"}


def test_zone_nav_parses_to_its_nodes_and_edges():
    nav = parse_zone_nav(zone_nav_bytes([(0, 0, 0), (480, 0, 0), (6000, 0, 0)], [(0, 1), (1, 0), (1, 2)]))

    assert nav.nodes[2] == (6000, 0, 0)
    assert nav.pairs == [(0, 1), (1, 0), (1, 2)]
    assert nav.link_edges() == [(1, 2)]


def test_zone_nav_takes_a_steep_climb_for_a_link():
    nav = ZoneNav([(0, 0, 0), (200, 0, 1100), (480, 0, 100)], [(0, 1), (0, 2)])
    assert nav.link_edges() == [(0, 1)]


def test_zone_nav_whose_sizes_do_not_add_up_is_refused():
    with pytest.raises(ValueError, match="left over"):
        parse_zone_nav(zone_nav_bytes([(0, 0, 0), (1, 1, 1)], [(0, 1)]) + b"\x00")
    with pytest.raises(ValueError, match="out of range"):
        parse_zone_nav(zone_nav_bytes([(0, 0, 0), (1, 1, 1)], [(0, 5)]))


def test_a_template_gives_its_prompt_and_its_location_records():
    data = template_bytes("GUI_00000042", [((1, 2, 3), ZONE), ((7000, 0, 50), ZONE)])
    lang = {("GUI", "00000042"): "Press X to Ride"}.get

    template = parse_interact_template("ZipLine", data, lambda stem, key: lang((stem, key), ""))

    assert template.prompt == "Press X to Ride"
    assert [zone for _, zone in template.ends] == [ZONE, ZONE]
    assert template.ends[1][0] == pytest.approx((7000, 0, 50))


def test_a_quests_title_before_the_prompt_is_not_the_prompt():
    data = template_bytes("GUI_00000042", quest_key="QuestTitle_00002250")
    lang = {("GUI", "00000042"): "Press X to Teleport", ("QuestTitle", "00002250"): "Jelly School"}

    template = parse_interact_template("NPC12", data, lambda stem, key: lang.get((stem, key), ""))

    assert (template.prompt, template.ride) == ("Press X to Teleport", None)


def test_a_quests_title_with_no_other_prompt_is_kept():
    data = template_bytes(None, quest_key="QuestTitle_00002250")
    lang = {("QuestTitle", "00002250"): "Jelly School"}

    template = parse_interact_template("Teleporter-Static", data, lambda stem, key: lang.get((stem, key), ""))

    assert template.prompt == "Jelly School"


def test_a_carpet_ride_gives_its_zone_and_the_landing_it_names():
    data = template_bytes("GUI_00000042", ride=(ZONE, "LeafTeleportLanding6A"))

    template = parse_interact_template("Leaf", data, lambda stem, key: "")

    assert template.ride == (ZONE, "LeafTeleportLanding6A")


def test_a_template_with_no_interactable_behavior_is_none():
    assert parse_interact_template("Rock", b"BINd" + bytes(40), lambda stem, key: "") is None


# --- landings ------------------------------------------------------------------------------


def _volume(name: str, at: tuple) -> Volume:
    return Volume(name, at, radius=90)


def test_a_volume_lands_where_its_name_matches_to_and_from_breaking_a_tie():
    named = {"From_Kraken_Isle": (100, 0, 0), "To_Kraken_Isle": (5000, 0, 0)}
    [link] = link_candidates([_volume("TeleportVol From Kraken Isle", (4900, 0, 0))], named)
    assert link.landing == "From_Kraken_Isle"


def test_a_volume_two_landings_fit_as_well_is_no_link():
    named = {"Isle East": (100, 0, 0), "Isle West": (5000, 0, 0)}
    assert link_candidates([_volume("TeleportVol Isle", (0, 0, 0))], named) == []


def test_a_volume_that_does_not_say_it_moves_is_no_link_candidate():
    named = {"Park": (0, 0, 0)}
    assert link_candidates([_volume("ParkPOI", (0, 0, 0)), _volume("Teleport Cinematic Park", (0, 0, 0))], named) == []


def test_a_ride_lands_on_the_arrival_point_past_its_far_end():
    ride = InteractTemplate("ZipLine-3", "Press X to Ride", (((0, 100, 0), ZONE), ((8000, 0, 0), ZONE)))
    named = {"Target-ToMajorIsland": (8800, 0, 0), "Start": (0, 0, 0)}

    [link] = interact_candidates(ZONE, [PlacedObject("AZ-ZipLine-3", (0, 0, 0), ride)], named, None)

    assert (link.kind, link.landing) == ("ride", "Target-ToMajorIsland")


def test_a_stone_lands_by_its_partner():
    stone = InteractTemplate("Stone", "")
    placed = [
        PlacedObject("WC_Triton_TeleporterA instance", (100, 100, 0), stone),
        PlacedObject("WC_Triton_TeleporterA_ToMain", (5000, 0, 0), stone),
    ]
    named = {"StreetA": (5050, 0, 0), "Hub": (150, 100, 0)}

    links = {link.name: link.landing for link in interact_candidates(ZONE, placed, named, None)}

    assert links == {"WC_Triton_TeleporterA instance": "StreetA", "WC_Triton_TeleporterA_ToMain": "Hub"}


def test_dragonspyres_stones_land_by_their_partners_by_letter_and_role():
    """Dragonspyre's Arena, as its files have it: each Main stone at the hub lands beside its
    Secondary, and each Secondary back at the hub. The names put the letter and the role in
    either order, and the hub's own stone, with no letter, goes nowhere."""
    hub_stone = InteractTemplate("DS_TeleportStoneMain", "")
    placed = [
        PlacedObject("ArenaTeleportStoneMain", (46, 4814, 0), hub_stone),
        PlacedObject("ArenaTeleportStoneMainA", (283, 5063, 0), InteractTemplate("DS_TeleportStoneA_Main", "")),
        PlacedObject("ArenaTeleportStoneMainB", (267, 4588, 0), InteractTemplate("DS_TeleportStoneB_Main", "")),
        PlacedObject(
            "DS_TeleportStoneC_Main instance", (-281, 4763, 0), InteractTemplate("DS_TeleportStoneC_Main", "")
        ),
        PlacedObject(
            "ArenaTeleportStoneSecondaryA", (22085, 21963, 0), InteractTemplate("DS_TeleportStoneA_Secondary", "")
        ),
        PlacedObject(
            "ArenaTeleportStoneSecondaryB", (20015, 44927, 30), InteractTemplate("DS_TeleportStoneB_Secondary", "")
        ),
        PlacedObject(
            "DS_TeleportStoneC_Secondary instance",
            (-15242, -19028, 30),
            InteractTemplate("DS_TeleportStoneC_Secondary", ""),
        ),
    ]
    named = {
        "FromOuterStones": (47, 4361, 30),
        "FromMainStoneA": (21798, 21970, 0),
        "FromMainStoneB": (20039, 45177, 30),
        "FromMainStoneC": (-15214, -19384, 30),
        "FromNecropolis": (-11119, -20026, 81),
        "FromAcademy": (20014, 51099, 0),
        "DS-TeleporterArch02": (429, 6769, 30),
    }

    links = {link.name: link.landing for link in interact_candidates(ZONE, placed, named, None)}

    assert links == {
        "ArenaTeleportStoneMainA": "FromMainStoneA",
        "ArenaTeleportStoneMainB": "FromMainStoneB",
        "DS_TeleportStoneC_Main instance": "FromMainStoneC",
        "ArenaTeleportStoneSecondaryA": "FromOuterStones",
        "ArenaTeleportStoneSecondaryB": "FromOuterStones",
        "DS_TeleportStoneC_Secondary instance": "FromOuterStones",
    }


def test_an_x_and_x_b_pair_each_land_by_the_other():
    placed = [
        PlacedObject("Tomb_Teleporter", (0, 0, 0), TELEPORT),
        PlacedObject("Tomb_Teleporter_B", (6000, 0, 0), TELEPORT),
    ]
    named = {"TombNear": (100, 0, 0), "TombFar": (6100, 0, 0)}

    links = {link.name: link.landing for link in interact_candidates(ZONE, placed, named, None)}

    assert links == {"Tomb_Teleporter": "TombFar", "Tomb_Teleporter_B": "TombNear"}


def _pair(first: str, second: str, template: InteractTemplate = TELEPORT) -> list[PlacedObject]:
    return [PlacedObject(first, (0, 0, 0), template), PlacedObject(second, (9000, 0, 0), template)]


_ISLAND_POINTS = {"From Island 01": (400, 0, 0), "From Island 02": (9400, 0, 0)}


@pytest.mark.parametrize(
    ("first", "second"),
    [("NPC12 instance", "NPC12-A instance"), ("AH-DARK_SafeCurrentSign 01", "AH-DARK_SafeCurrentSign 01")],
    ids=["x and x-a", "one tag"],
)
def test_the_two_ends_of_a_pair_each_land_by_the_other(first, second):
    links = interact_candidates(ZONE, _pair(first, second), _ISLAND_POINTS, None)

    assert [(link.name, link.source[0], link.landing) for link in links] == [
        (first, 0, "From Island 02"),
        (second, 9000, "From Island 01"),
    ]


def test_a_pair_with_no_arrival_point_near_the_partner_is_none():
    """The Crypt's twins: the only point there is lies thousands of units from either."""
    named = {"Storm Island Arrive": (4500, 9000, 0)}

    assert interact_candidates(ZONE, _pair("Teleporter-Static", "Teleporter-Static"), named, None) == []


def test_three_objects_sharing_a_tag_are_no_pair():
    placed = [*_pair("Theodolite", "Theodolite"), PlacedObject("Theodolite", (4000, 0, 0), TELEPORT)]

    assert interact_candidates(ZONE, placed, _ISLAND_POINTS, None) == []


def test_two_objects_sharing_a_tag_that_are_not_for_travel_are_no_pair():
    chair = InteractTemplate("Chair", "Sit")

    assert interact_candidates(ZONE, _pair("Chair", "Chair", chair), _ISLAND_POINTS, None) == []


def test_a_teleporters_top_and_bottom_each_land_by_the_other_whatever_their_prompt_says():
    use = InteractTemplate("Bale_Teleport_2_TOP", "Press X to Use")
    # The two ends are far apart in height alone, so the landing is nearest in all three axes.
    placed = [PlacedObject("Teleport_2_TOP", (0, 0, 0), use), PlacedObject("Teleport_2_BOTTOM", (60, 0, 12000), use)]
    named = {"From_TOP": (300, 0, 0), "From_BOTTOM": (200, 0, 12000)}

    links = {link.name: link.landing for link in interact_candidates(ZONE, placed, named, None)}

    assert links == {"Teleport_2_TOP": "From_BOTTOM", "Teleport_2_BOTTOM": "From_TOP"}


def test_a_top_and_bottom_that_are_no_teleporter_are_no_pair():
    shelf = InteractTemplate("Bookshelf_TOP", "Press X to Use")
    placed = [PlacedObject("Shelf_TOP", (0, 0, 0), shelf), PlacedObject("Shelf_BOTTOM", (0, 0, 9000), shelf)]
    named = {"Up": (0, 0, 9000), "Down": (0, 0, 0)}

    assert interact_candidates(ZONE, placed, named, None) == []


def test_a_carpet_ride_lands_on_the_point_it_names_however_far_that_is_from_another():
    leaf = InteractTemplate("Leaf", "", ride=(ZONE, "Landing6A"))
    # A nearer point to where its partner would stand: the ride's own word wins.
    named = {"Landing3B": (9000, 0, 0), "Landing6A": (9350, 0, 0)}

    [link] = interact_candidates(ZONE, [PlacedObject("Leaf-ToBird", (0, 0, 0), leaf)], named, None)

    assert (link.kind, link.landing, link.target) == ("ride", "Landing6A", (9350, 0, 0))


@pytest.mark.parametrize(
    "ride", [(ZONE, "Sphinx Island Arrive"), ("Test/T_Elsewhere", "Here")], ids=["no such point", "another zone"]
)
def test_a_carpet_ride_that_leaves_the_zone_is_no_link(ride):
    boat = InteractTemplate("BoatRide", "Press X to Ride", ride=ride)
    # zone.nav has an edge from it, which would make a link of any other travel object.
    nav = ZoneNav([(50, 0, 0), (9000, 0, 0)], [(0, 1), (1, 0)])

    assert interact_candidates(ZONE, [PlacedObject("Boat", (0, 0, 0), boat)], {"Here": (9000, 0, 0)}, nav) == []


def test_a_travel_object_lands_where_its_zone_nav_edge_ends():
    ladder = InteractTemplate("Ladder", "Climb")
    nav = ZoneNav([(50, 0, 0), (60, 0, 800)], [(0, 1), (1, 0)])
    named = {"Ladder 01 top": (70, 0, 810), "Ladder 01 foot": (0, 0, 0)}

    [link] = interact_candidates(ZONE, [PlacedObject("Ladder 01", (0, 0, 0), ladder)], named, nav)

    assert (link.kind, link.landing) == ("interact", "Ladder 01 top")


def test_an_object_that_is_not_for_travel_is_no_link_but_a_named_rope_with_no_prompt_is():
    nav = ZoneNav([(0, 0, 0), (0, 0, 900)], [(0, 1)])
    named = {"Top": (0, 0, 900)}
    chair = PlacedObject("Chair", (0, 0, 0), InteractTemplate("Chair", "Sit"))
    rope = PlacedObject("Rope", (0, 0, 0), InteractTemplate("ClimbingRope", ""))

    assert interact_candidates(ZONE, [chair], named, nav) == []
    assert [link.name for link in interact_candidates(ZONE, [rope], named, nav)] == ["Rope"]


def _islands():
    """Two pieces of floor no walk joins, 2000 apart."""
    grid = Grid(walkable_triangles([mesh(floor(0, 0, 1000, 1000, 0), floor(3000, 0, 4000, 1000, 0))]))
    passable = grid.passable()
    return grid, passable, pieces(grid, passable)


def test_a_volume_link_joins_two_pieces_of_floor_and_an_exit_on_its_own_piece_is_none():
    grid, passable, label = _islands()
    volumes = [_volume("TeleportVol To Isle", (500, 500, 0)), _volume("TeleportVol Street to Cavern", (200, 800, 0))]
    named = {"Target To Isle": (3500, 500, 0), "Target From Isle": (300, 300, 0), "Cavern to Street": (300, 700, 0)}

    links = zone_links(ZONE, grid, passable, label, volumes, [], named, None)

    assert [(link.name, link.landing) for link in links] == [("TeleportVol To Isle", "Target To Isle")]


def test_an_object_at_a_volume_is_the_pad_drawn_there():
    grid, passable, label = _islands()
    volumes = [_volume("TeleportVol To Isle", (500, 500, 0))]
    named = {"Target To Isle": (3500, 500, 0)}
    pad = [PlacedObject("Telepapad", (520, 500, 0), TELEPORT), PlacedObject("Telepapad_B", (3500, 400, 0), TELEPORT)]

    links = zone_links(ZONE, grid, passable, label, volumes, pad, named, None)

    assert [link.name for link in links] == ["TeleportVol To Isle"]


@pytest.mark.parametrize(
    ("volume", "teleports", "second", "kept"),
    [
        ("ActivatorVolume_Goal", frozenset(), "Telepapad_B", ["Telepapad"]),
        ("ActivatorVolume_Goal", frozenset(), "Other", []),
        ("ActivatorVolume_Goal", frozenset({"ActivatorVolume_Goal"}), "Telepapad_B", []),
        ("TeleportVol Pad", frozenset(), "Telepapad_B", []),
    ],
    ids=["a pair in a quest's activator", "no pair", "it teleports", "it says it does"],
)
def test_a_quests_activator_hides_an_object_unless_it_is_one_end_of_a_pair(volume, teleports, second, kept):
    """Eastern Sea's traveler stands in a quest goal's activator volume, which is no pad. Alone,
    an object is still hidden by one: the wider rule predates the pairs."""
    grid, passable, label = _islands()
    nav = ZoneNav([(520, 500, 0), (3480, 400, 0)], [(0, 1)])
    placed = [PlacedObject("Telepapad", (520, 500, 0), TELEPORT), PlacedObject(second, (3500, 400, 0), TELEPORT)]
    named = {"Target Isle": (3500, 400, 0), "Target Home": (520, 500, 0)}

    links = zone_links(ZONE, grid, passable, label, [_volume(volume, (500, 500, 0))], placed, named, nav, teleports)

    assert [link.name for link in links if link.name == "Telepapad"] == kept


def test_an_object_on_one_piece_is_kept_only_as_a_long_shortcut():
    grid = Grid(walkable_triangles([mesh(floor(0, 0, 4000, 1000, 0))]))
    passable = grid.passable()
    label = pieces(grid, passable)
    placed = [
        PlacedObject("Near", (500, 500, 0), TELEPORT),
        PlacedObject("Near_B", (900, 500, 0), TELEPORT),
        PlacedObject("Far", (200, 200, 0), TELEPORT),
        PlacedObject("Far_B", (3800, 200, 0), TELEPORT),
    ]
    named = {"by near": (560, 500, 0), "by near b": (860, 500, 0), "by far": (260, 200, 0), "by far b": (3740, 200, 0)}

    links = zone_links(ZONE, grid, passable, label, [], placed, named, None)

    assert sorted(link.name for link in links) == ["Far", "Far_B"]


@pytest.mark.parametrize(
    ("first", "second"),
    [("Far-A", "Far"), ("Far", "Far"), ("Far_TOP", "Far_BOTTOM")],
    ids=["x and x-a", "one tag", "top and bottom"],
)
def test_a_pair_found_by_less_than_x_and_x_b_is_a_link_only_between_pieces_of_floor(first, second):
    named = {"by first": (260, 200, 0), "by second": (3740, 200, 0)}
    placed = [PlacedObject(first, (200, 200, 0), TELEPORT), PlacedObject(second, (3800, 200, 0), TELEPORT)]
    whole = Grid(walkable_triangles([mesh(floor(0, 0, 4000, 1000, 0))]))
    split, split_passable, split_label = _islands()

    on_one = zone_links(ZONE, whole, whole.passable(), pieces(whole, whole.passable()), [], placed, named, None)
    between = zone_links(ZONE, split, split_passable, split_label, [], placed, named, None)

    assert on_one == []
    assert sorted(link.landing for link in between) == ["by first", "by second"]


def test_a_zones_exits_are_its_teleport_volumes_that_are_not_its_links():
    gate, isle, park = (
        _volume("Gate", (0, 0, 0)),
        _volume("TeleportVol To Isle", (500, 0, 0)),
        _volume("Park", (9, 9, 0)),
    )
    link = Link(isle.name, isle.center, "Target To Isle", (3500, 0, 0))

    assert zone_exits([gate, isle, park], frozenset({"Gate", "TeleportVol To Isle"}), [link]) == [gate]


def test_a_link_costs_seconds_by_its_kind_and_is_taken_nearer_a_volume_than_an_object():
    volume, press, ride = (Link("v", (0, 0, 0), "a", (1, 1, 1), kind) for kind in ("volume", "interact", "ride"))
    assert (volume.seconds, press.seconds, ride.seconds) == (4, 6, 20)
    assert volume.reach < press.reach
    assert math.isclose(ride.reach, press.reach)


def test_a_teleporting_volume_its_name_does_not_pair_is_a_link_by_zone_nav_and_no_exit():
    grid, passable, label = _islands()
    passage = _volume("Activator Volume", (500, 500, 0))
    nav = ZoneNav([(520, 500, 0), (3480, 500, 0)], [(0, 1), (1, 0)])
    named = {"FromMain": (3500, 500, 0)}
    teleports = frozenset({passage.name})

    links = zone_links(ZONE, grid, passable, label, [passage], [], named, nav, teleports)

    assert [(link.name, link.landing) for link in links] == [("Activator Volume", "FromMain")]
    assert zone_exits([passage], teleports, links) == []


def test_an_activator_no_trigger_teleports_from_is_no_link_by_zone_nav():
    grid, passable, label = _islands()
    nav = ZoneNav([(520, 500, 0), (3480, 500, 0)], [(0, 1), (1, 0)])
    named = {"FromMain": (3500, 500, 0)}

    assert zone_links(ZONE, grid, passable, label, [_volume("Activator Volume", (500, 500, 0))], [], named, nav) == []


def test_a_teleporting_volume_whose_zone_nav_edge_lands_on_its_own_piece_stays_an_exit():
    grid = Grid(walkable_triangles([mesh(floor(0, 0, 4000, 1000, 0))]))
    passable = grid.passable()
    exit_ = _volume("Activator Volume", (500, 500, 0))
    nav = ZoneNav([(520, 500, 0), (3480, 500, 0)], [(0, 1), (1, 0)])
    teleports = frozenset({exit_.name})

    links = zone_links(
        ZONE, grid, passable, pieces(grid, passable), [exit_], [], {"Far": (3500, 500, 0)}, nav, teleports
    )

    assert links == []
    assert zone_exits([exit_], teleports, links) == [exit_]


def test_the_teleport_volume_beside_start_is_the_way_out_whatever_zone_nav_says():
    grid, passable, label = _islands()
    exit_ = _volume("TeleportVol_Teleport source", (500, 500, 0))
    nav = ZoneNav([(520, 500, 0), (3480, 500, 0)], [(0, 1), (1, 0)])
    named = {"Start": (300, 300, 0), "Land_B_to_Kaiju": (3500, 500, 0)}
    teleports = frozenset({exit_.name})

    links = zone_links(ZONE, grid, passable, label, [exit_], [], named, nav, teleports)

    assert links == []
    assert zone_exits([exit_], teleports, links) == [exit_]


def test_a_zone_nav_link_is_kept_where_another_teleport_volume_is_nearer_start():
    grid, passable, label = _islands()
    exit_, passage = _volume("Exit", (100, 100, 0)), _volume("Activator Volume", (900, 900, 0))
    nav = ZoneNav([(920, 900, 0), (3480, 500, 0)], [(0, 1), (1, 0)])
    named = {"Start": (100, 300, 0), "FromMain": (3500, 500, 0)}
    teleports = frozenset({exit_.name, passage.name})

    links = zone_links(ZONE, grid, passable, label, [exit_, passage], [], named, nav, teleports)

    assert [(link.name, link.landing) for link in links] == [("Activator Volume", "FromMain")]
    assert zone_exits([exit_, passage], teleports, links) == [exit_]


@pytest.mark.parametrize(
    ("named", "expected"),
    [
        ({"Start": (500, 1499, 0)}, ("Activator Volume", (500, 500, 0))),
        ({"Start": (500, 1501, 0)}, None),
        ({"FromMain": (500, 500, 0)}, None),
    ],
)
def test_the_way_out_is_the_teleport_volume_nearest_start_within_reach(named, expected):
    assert START_EXIT_REACH == 1000
    volumes = [_volume("Activator Volume", (500, 500, 0)), _volume("Not a teleport", (500, 1400, 0))]

    assert start_exit(volumes, frozenset({"Activator Volume"}), named) == expected
