from app.names import match_building, name_score

BUILDINGS = ["Halcyon Tower", "Meridian One", "Meridian Plaza", "Corlett Building", "Bramwell House", "Bramwell Annex"]


def test_building_aliases_from_every_source():
    cases = {
        "HALCYON TWR": "Halcyon Tower",
        "Halcyon Twr": "Halcyon Tower",
        "MERIDIAN 1": "Meridian One",
        "Meridian One Bldg": "Meridian One",
        "Meridian One Bldg (OLD - DO NOT USE)": "Meridian One",
        "MERIDIAN PLZ": "Meridian Plaza",
        "CORLETT BLDG": "Corlett Building",
        "Corlett": "Corlett Building",
        "BRAMWELL HSE": "Bramwell House",
        "BRAMWELL ANX": "Bramwell Annex",
        "Bramwell Annex": "Bramwell Annex",
        "Halcyon": "Halcyon Tower",
    }
    for alias, expected in cases.items():
        assert match_building(alias, BUILDINGS)[0] == expected, alias


def test_ambiguous_or_unknown_buildings_do_not_match():
    assert match_building("Meridian", BUILDINGS)[0] is None
    assert match_building("Bramwell", BUILDINGS)[0] is None
    assert match_building("TRAINING ROOM - HQ", BUILDINGS)[0] is None
    assert match_building("the building", BUILDINGS)[0] is None


def test_person_name_forms():
    assert name_score("Gloria Ramirez", "Gloria", "Ramirez") == 1.0
    assert name_score("Ramirez, Gloria", "Gloria", "Ramirez") == 1.0
    assert name_score("Angela B.", "Angela", "Brown") == 0.85
    assert name_score("Angela B.", "Angela", "Moore") == 0.0
    assert name_score("F. Berisha", "Fatmire", "Berisha") == 0.85
    assert name_score("F. Berisha", "Teuta", "Berisha") == 0.0
    assert name_score("Jelena", "Jelena", "Jovanovic") == 0.6
    assert name_score("Hector L.", "Hector", "Lopez") == 0.85
    assert name_score("Hector L.", "Hector", "Perez") == 0.0
