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


def test_accents_apostrophes_hyphens_and_compound_surnames():
    assert name_score("Biljana Jovanović", "Biljana", "JOVANOVIĆ") == 1.0
    assert name_score("Biljana Jovanovic", "Biljana", "JOVANOVIĆ") == 1.0
    assert name_score("Sean O'Brien", "Sean", "O'BRIEN") == 1.0
    assert name_score("Ana Smith-Jones", "Ana", "SMITH-JONES") == 1.0
    assert name_score("Lucia de la Cruz", "Lucia", "DE LA CRUZ") == 1.0
    assert name_score("Mary Ann Lee", "Mary Ann", "LEE") == 1.0
    assert name_score("Cruz, Lucia", "Lucia", "DE LA CRUZ") == 0.85
    assert name_score("Lucia Cruz", "Lucia", "CRUZ") == 1.0
    assert name_score("Lucia Morales", "Lucia", "CRUZ") == 0.0
    assert name_score("LOPEZ, ANA MARIA", "Ana", "LOPEZ") == 1.0


def test_chat_export_in_24_hour_and_android_formats(tmp_path):
    from app.sources import read_chat
    (tmp_path / "callouts").mkdir()
    (tmp_path / "callouts" / "chat.txt").write_text(
        "[10/07/26, 21:47:00] Carmen Ortiz: Jelena out tonight\n"
        "10/08/26, 9:05 AM - Paul Brennan: got it\n", encoding="utf-8")
    msgs = read_chat(tmp_path)
    assert [(m.ref, m.author, m.text) for m in msgs] == [
        ("2026-10-07 21:47:00", "Carmen Ortiz", "Jelena out tonight"),
        ("2026-10-08 09:05:00", "Paul Brennan", "got it")]
