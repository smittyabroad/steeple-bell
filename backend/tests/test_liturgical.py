from __future__ import annotations

from datetime import date

from app.scheduler.liturgical import advent_start, easter_sunday, liturgical_season, orthodox_pascha, upcoming_feasts


def test_computus_easter_dates() -> None:
    assert easter_sunday(2025) == date(2025, 4, 20)
    assert easter_sunday(2026) == date(2026, 4, 5)
    assert easter_sunday(2027) == date(2027, 3, 28)


def test_orthodox_pascha_dates() -> None:
    assert orthodox_pascha(2025) == date(2025, 4, 20)
    assert orthodox_pascha(2026) == date(2026, 4, 12)
    assert orthodox_pascha(2027) == date(2027, 5, 2)


def test_liturgical_seasons_episcopal_2026() -> None:
    # Christmas (Dec 25 - Jan 5) & Epiphany (Jan 6 - Feb 17)
    assert liturgical_season(date(2026, 1, 5), "episcopal") == "christmas"
    assert liturgical_season(date(2026, 1, 6), "episcopal") == "epiphany"
    assert liturgical_season(date(2026, 2, 1), "episcopal") == "epiphany"
    assert liturgical_season(date(2026, 2, 17), "episcopal") == "epiphany"
    assert liturgical_season(date(2026, 12, 25), "episcopal") == "christmas"

    # Ash Wednesday 2026 = April 5 - 46 days = Feb 18
    assert liturgical_season(date(2026, 2, 18), "episcopal") == "lent"
    assert liturgical_season(date(2026, 4, 2), "episcopal") == "lent"  # Maundy Thursday

    # Good Friday 2026 = April 3
    assert liturgical_season(date(2026, 4, 3), "episcopal") == "good_friday"

    # Easter through Pentecost (May 24, 2026)
    assert liturgical_season(date(2026, 4, 5), "episcopal") == "easter"
    assert liturgical_season(date(2026, 5, 24), "episcopal") == "pentecost"
    assert liturgical_season(date(2026, 5, 25), "episcopal") == "ordinary"

    # Advent 2026 starts Nov 29
    assert advent_start(2026) == date(2026, 11, 29)
    assert liturgical_season(date(2026, 11, 29), "episcopal") == "advent"
    assert liturgical_season(date(2026, 12, 24), "episcopal") == "advent"


def test_other_traditions_2026() -> None:
    # Catholic: Baptism of the Lord 2026 = Jan 11 (Sunday after Jan 6), Jan 12 is Ordinary
    assert liturgical_season(date(2026, 1, 11), "catholic") == "christmas"
    assert liturgical_season(date(2026, 1, 12), "catholic") == "ordinary"

    # Orthodox Revised Julian: Clean Monday 2026 = Apr 12 - 48 = Feb 23
    assert liturgical_season(date(2026, 2, 23), "orthodox") == "lent"
    assert liturgical_season(date(2026, 4, 10), "orthodox") == "good_friday"
    assert liturgical_season(date(2026, 4, 12), "orthodox") == "easter"
    assert liturgical_season(date(2026, 11, 15), "orthodox") == "advent"

    # Orthodox Old Calendar: Nativity Jan 7, Theophany Jan 19
    assert liturgical_season(date(2026, 1, 7), "orthodox_old") == "christmas"
    assert liturgical_season(date(2026, 1, 19), "orthodox_old") == "epiphany"

    # Lutheran: includes Reformation Day
    luth_feasts = {f["name"] for f in upcoming_feasts(2026, "lutheran")}
    assert "Reformation Day" in luth_feasts
    assert liturgical_season(date(2026, 1, 6), "lutheran") == "epiphany"
