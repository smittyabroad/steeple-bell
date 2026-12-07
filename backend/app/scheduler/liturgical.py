from __future__ import annotations

from datetime import date, timedelta
from typing import Any

TRADITIONS: dict[str, dict[str, str]] = {
    "episcopal": {
        "name": "Episcopal (BCP)",
        "description": "The Episcopal Church — Book of Common Prayer calendar",
    },
    "anglican": {
        "name": "Anglican",
        "description": "Anglican Communion / Church of England calendar",
    },
    "catholic": {
        "name": "Roman Catholic",
        "description": "General Roman Calendar (Ordinary Time I & II)",
    },
    "orthodox": {
        "name": "Eastern Orthodox (Revised Julian)",
        "description": "Orthodox Pascha with Revised Julian fixed feasts",
    },
    "orthodox_old": {
        "name": "Eastern Orthodox (Old Calendar)",
        "description": "Orthodox Pascha with Old Julian fixed feasts (+13 days)",
    },
    "lutheran": {
        "name": "Lutheran",
        "description": "Lutheran Service Book / ELCA & LCMS liturgical year",
    },
    "protestant": {
        "name": "Protestant / General Christian",
        "description": "Advent, Christmas, Holy Week, Easter & General Sundays",
    },
}

SEASON_COLORS: dict[str, str] = {
    "advent": "purple",
    "lent": "purple",
    "christmas": "white",
    "easter": "white",
    "epiphany": "white",
    "pentecost": "red",
    "good_friday": "black",
    "ordinary": "green",
}


def season_color(season: str) -> str:
    return SEASON_COLORS.get(season, "green")


def easter_sunday(year: int) -> date:
    """Compute Western (Gregorian) Easter Sunday using the Anonymous Gregorian Computus."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def orthodox_pascha(year: int) -> date:
    """Compute Eastern Orthodox Pascha (Meeus Julian Computus converted to Gregorian)."""
    a = year % 4
    b = year % 7
    c = year % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month = (d + e + 114) // 31
    day = ((d + e + 114) % 31) + 1
    julian_date = date(year, month, day)
    century = year // 100
    julian_to_gregorian_days = century - (century // 4) - 2
    return julian_date + timedelta(days=julian_to_gregorian_days)


def advent_start(year: int) -> date:
    """First Sunday of Advent (4th Sunday before Christmas Day)."""
    christmas = date(year, 12, 25)
    days_since_sunday = (christmas.weekday() + 1) % 7
    if days_since_sunday == 0:
        days_since_sunday = 7
    fourth_sunday = christmas - timedelta(days=days_since_sunday)
    return fourth_sunday - timedelta(days=21)


def _catholic_baptism_of_lord(year: int) -> date:
    """Sunday after Jan 6 (or Monday Jan 7/8 if Jan 6 is Sunday)."""
    epiphany = date(year, 1, 6)
    days_to_sunday = (6 - epiphany.weekday()) % 7
    if days_to_sunday == 0:
        days_to_sunday = 7
    return epiphany + timedelta(days=days_to_sunday)


def _thanksgiving_us(year: int) -> date:
    nov1 = date(year, 11, 1)
    days_to_thu = (3 - nov1.weekday()) % 7
    return nov1 + timedelta(days=days_to_thu + 21)


def liturgical_season(d: date, tradition: str = "episcopal") -> str:
    """Return default liturgical profile slug for a given date and church tradition."""
    trad = tradition if tradition in TRADITIONS else "episcopal"
    year = d.year

    if trad == "orthodox":
        pascha = orthodox_pascha(year)
        clean_mon = pascha - timedelta(days=48)
        great_fri = pascha - timedelta(days=2)
        pentecost = pascha + timedelta(days=49)
        if d >= date(year, 12, 25) or d <= date(year, 1, 5):
            return "christmas"
        if date(year, 1, 6) <= d <= date(year, 1, 14):
            return "epiphany"
        if date(year, 11, 15) <= d <= date(year, 12, 24):
            return "advent"
        if d == great_fri:
            return "good_friday"
        if clean_mon <= d < pascha:
            return "lent"
        if d == pentecost:
            return "pentecost"
        if pascha <= d < pentecost:
            return "easter"
        return "ordinary"

    if trad == "orthodox_old":
        pascha = orthodox_pascha(year)
        clean_mon = pascha - timedelta(days=48)
        great_fri = pascha - timedelta(days=2)
        pentecost = pascha + timedelta(days=49)
        # Old Calendar (13 days offset on fixed feasts)
        if d >= date(year, 11, 28) or d <= date(year, 1, 6):
            return "advent"
        if date(year, 1, 7) <= d <= date(year, 1, 18):
            return "christmas"
        if date(year, 1, 19) <= d <= date(year, 1, 27):
            return "epiphany"
        if d == great_fri:
            return "good_friday"
        if clean_mon <= d < pascha:
            return "lent"
        if d == pentecost:
            return "pentecost"
        if pascha <= d < pentecost:
            return "easter"
        return "ordinary"

    easter = easter_sunday(year)
    ash_wed = easter - timedelta(days=46)
    good_fri = easter - timedelta(days=2)
    pentecost = easter + timedelta(days=49)
    adv_start = advent_start(year)

    if trad == "protestant":
        if d >= date(year, 12, 25) or d <= date(year, 1, 1):
            return "christmas"
        if date(year, 12, 1) <= d <= date(year, 12, 24):
            return "advent"
        if d == good_fri:
            return "good_friday"
        if (easter - timedelta(days=7)) <= d < easter:
            return "lent"
        if d == pentecost:
            return "pentecost"
        if easter <= d <= (easter + timedelta(days=7)):
            return "easter"
        return "ordinary"

    if trad == "catholic":
        baptism = _catholic_baptism_of_lord(year)
        if d >= date(year, 12, 25) or d <= baptism:
            return "christmas"
        if adv_start <= d <= date(year, 12, 24):
            return "advent"
        if d == good_fri:
            return "good_friday"
        if ash_wed <= d < easter:
            return "lent"
        if d == pentecost:
            return "pentecost"
        if easter <= d < pentecost:
            return "easter"
        return "ordinary"

    # Episcopal, Anglican, Lutheran
    if d >= date(year, 12, 25) or d <= date(year, 1, 5):
        return "christmas"
    if date(year, 1, 6) <= d < ash_wed:
        return "epiphany"
    if adv_start <= d <= date(year, 12, 24):
        return "advent"
    if d == good_fri:
        return "good_friday"
    if ash_wed <= d < easter:
        return "lent"
    if d == pentecost:
        return "pentecost"
    if easter <= d < pentecost:
        return "easter"
    return "ordinary"


def upcoming_feasts(year: int, tradition: str = "episcopal") -> list[dict[str, Any]]:
    trad = tradition if tradition in TRADITIONS else "episcopal"

    if trad in ("orthodox", "orthodox_old"):
        pascha = orthodox_pascha(year)
        if trad == "orthodox":
            feasts = [
                ("Theophany", date(year, 1, 6), "epiphany"),
                ("Clean Monday (Great Lent)", pascha - timedelta(days=48), "lent"),
                ("Annunciation", date(year, 3, 25), "lent"),
                ("Lazarus Saturday", pascha - timedelta(days=8), "lent"),
                ("Palm Sunday", pascha - timedelta(days=7), "lent"),
                ("Great & Holy Friday", pascha - timedelta(days=2), "good_friday"),
                ("Pascha (Resurrection)", pascha, "easter"),
                ("Ascension", pascha + timedelta(days=39), "easter"),
                ("Pentecost", pascha + timedelta(days=49), "pentecost"),
                ("Dormition of the Theotokos", date(year, 8, 15), "ordinary"),
                ("Nativity Fast Begins", date(year, 11, 15), "advent"),
                ("Nativity of Christ", date(year, 12, 25), "christmas"),
            ]
        else:
            feasts = [
                ("Nativity of Christ (Old Cal.)", date(year, 1, 7), "christmas"),
                ("Theophany (Old Cal.)", date(year, 1, 19), "epiphany"),
                ("Clean Monday (Great Lent)", pascha - timedelta(days=48), "lent"),
                ("Lazarus Saturday", pascha - timedelta(days=8), "lent"),
                ("Palm Sunday", pascha - timedelta(days=7), "lent"),
                ("Great & Holy Friday", pascha - timedelta(days=2), "good_friday"),
                ("Pascha (Resurrection)", pascha, "easter"),
                ("Ascension", pascha + timedelta(days=39), "easter"),
                ("Pentecost", pascha + timedelta(days=49), "pentecost"),
                ("Dormition (Old Cal.)", date(year, 8, 28), "ordinary"),
                ("Nativity Fast Begins", date(year, 11, 28), "advent"),
            ]
        return [{"name": n, "date": dt.isoformat(), "season": s, "color": season_color(s)} for n, dt, s in feasts]

    easter = easter_sunday(year)
    adv = advent_start(year)

    if trad == "catholic":
        feasts = [
            ("Epiphany", date(year, 1, 6), "christmas"),
            ("Baptism of the Lord", _catholic_baptism_of_lord(year), "christmas"),
            ("Ash Wednesday", easter - timedelta(days=46), "lent"),
            ("Palm Sunday", easter - timedelta(days=7), "lent"),
            ("Holy Thursday", easter - timedelta(days=3), "lent"),
            ("Good Friday", easter - timedelta(days=2), "good_friday"),
            ("Easter Sunday", easter, "easter"),
            ("Pentecost", easter + timedelta(days=49), "pentecost"),
            ("Assumption of Mary", date(year, 8, 15), "ordinary"),
            ("All Saints' Day", date(year, 11, 1), "ordinary"),
            ("First Sunday of Advent", adv, "advent"),
            ("Christmas Day", date(year, 12, 25), "christmas"),
        ]
    elif trad == "lutheran":
        feasts = [
            ("Epiphany", date(year, 1, 6), "epiphany"),
            ("Ash Wednesday", easter - timedelta(days=46), "lent"),
            ("Palm Sunday", easter - timedelta(days=7), "lent"),
            ("Maundy Thursday", easter - timedelta(days=3), "lent"),
            ("Good Friday", easter - timedelta(days=2), "good_friday"),
            ("Easter Day", easter, "easter"),
            ("Ascension Day", easter + timedelta(days=39), "easter"),
            ("Day of Pentecost", easter + timedelta(days=49), "pentecost"),
            ("Trinity Sunday", easter + timedelta(days=56), "ordinary"),
            ("Reformation Day", date(year, 10, 31), "ordinary"),
            ("First Sunday in Advent", adv, "advent"),
            ("Christmas Day", date(year, 12, 25), "christmas"),
        ]
    elif trad == "protestant":
        feasts = [
            ("Palm Sunday", easter - timedelta(days=7), "lent"),
            ("Good Friday", easter - timedelta(days=2), "good_friday"),
            ("Easter Sunday", easter, "easter"),
            ("Pentecost Sunday", easter + timedelta(days=49), "pentecost"),
            ("Thanksgiving Day", _thanksgiving_us(year), "ordinary"),
            ("Advent Begins", date(year, 12, 1), "advent"),
            ("Christmas Day", date(year, 12, 25), "christmas"),
        ]
    else:
        # Episcopal / Anglican
        feasts = [
            ("The Epiphany", date(year, 1, 6), "epiphany"),
            ("Ash Wednesday", easter - timedelta(days=46), "lent"),
            ("Palm Sunday", easter - timedelta(days=7), "lent"),
            ("Maundy Thursday", easter - timedelta(days=3), "lent"),
            ("Good Friday", easter - timedelta(days=2), "good_friday"),
            ("Easter Day", easter, "easter"),
            ("Ascension Day", easter + timedelta(days=39), "easter"),
            ("Day of Pentecost", easter + timedelta(days=49), "pentecost"),
            ("Trinity Sunday", easter + timedelta(days=56), "ordinary"),
            ("All Saints' Day", date(year, 11, 1), "ordinary"),
            ("First Sunday of Advent", adv, "advent"),
            ("Christmas Day", date(year, 12, 25), "christmas"),
        ]

    return [{"name": n, "date": dt.isoformat(), "season": s, "color": season_color(s)} for n, dt, s in feasts]
