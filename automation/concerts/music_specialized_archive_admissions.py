"""Editorial admissions from explicitly reviewed, corroborated festival editions.

An entry pins the complete existing edition row, including its lineup and both
sources. A festival name or even its official domain alone is not authority.
Extending the registry requires review of the individual editions; generic
archive observations, future/cancelled dates and changes stay discovery-only.
No external identity, genre, actual performance or event is authorized here.
"""
import hashlib
import json

# (festival, start, end, official source) -> canonical row SHA256.
# Bloodstock: the 16 official archive / independent setlist intersections
# already committed through PRs 1726, 1727 and 1729.
REVIEWED_EDITIONS = {
    ('bloodstock-open-air', '2010-08-12', '2010-08-15') +
    ('https://bloodstock.uk.com/events/boa-2010/history',):
        '54a0d552d9df67a1d272038298858765799eb05ede61d094340588d10ea4cc71',
    ('bloodstock-open-air', '2011-08-11', '2011-08-14') +
    ('https://bloodstock.uk.com/events/boa-2011/history',):
        '55778145f3a4ec07bcf3872d0717c38ff8d72eaca5668d600f3717828fa891f1',
    ('bloodstock-open-air', '2012-08-09', '2012-08-12') +
    ('https://bloodstock.uk.com/events/boa-2012/history',):
        'f32e0ad83efe52b252d65d1d63dcf70ca43d685cd2aeab13d0228d53198ff524',
    ('bloodstock-open-air', '2013-08-08', '2013-08-11') +
    ('https://bloodstock.uk.com/events/boa-2013/history',):
        'ee244c11e42f44625cc2ef4d302da5f6b279b6ba5f4fde3b411052f287eab1c3',
    ('bloodstock-open-air', '2014-08-07', '2014-08-10') +
    ('https://bloodstock.uk.com/events/boa-2014/history',):
        '7a76cf3cce4c97c030d56acb0b51a7dbe170371b5f40d6128d4d11201ba85aef',
    ('bloodstock-open-air', '2015-08-06', '2015-08-09') +
    ('https://bloodstock.uk.com/events/boa-2015/history',):
        'a4b15b8f41df3a49ca8ea7d19c8d008d7153ccbaf6721397bab8d26985cafaa1',
    ('bloodstock-open-air', '2016-08-11', '2016-08-14') +
    ('https://bloodstock.uk.com/events/boa-2016/history',):
        'a2c537edba751a332f8d5b1ebee53915890dfd5b76f7fa23b2312641534ba6b1',
    ('bloodstock-open-air', '2017-08-10', '2017-08-13') +
    ('https://bloodstock.uk.com/events/boa-2017/history',):
        'c74416e8b74549640ae900a786ff7ee396665dcd787aa166303d9961467f5430',
    ('bloodstock-open-air', '2018-08-09', '2018-08-12') +
    ('https://bloodstock.uk.com/events/boa-2018/history',):
        'ca3431fe9e9763ac04482d32c2581c4c26234720d25601c6016a7b734a777422',
    ('bloodstock-open-air', '2019-08-08', '2019-08-11') +
    ('https://bloodstock.uk.com/events/boa-2019/history',):
        'd52d6fb1aba7aa8ed649a929ea2aaa361ff5f2db62d7988758f6be24e381c35c',
    ('bloodstock-open-air', '2021-08-11', '2021-08-15') +
    ('https://bloodstock.uk.com/events/boa-2021/history',):
        '0907f719da40b1a811b39a557cee0fde2ef03ce692f5d66495b172ae22e97d07',
    ('bloodstock-open-air', '2022-08-11', '2022-08-14') +
    ('https://bloodstock.uk.com/events/boa-2022/history',):
        '920c80c27b9af781ea0cd9c7d754f70a5cc26937254579bb6e259e9350be6c69',
    ('bloodstock-open-air', '2023-08-10', '2023-08-13') +
    ('https://bloodstock.uk.com/events/boa-2023/history',):
        'c8415183bb2c5ef79fdbf4253d27f29e7ef4a0f5bd41264803b31362456fe293',
    ('bloodstock-open-air', '2024-08-08', '2024-08-11') +
    ('https://bloodstock.uk.com/events/boa-2024/history',):
        '557b0dc7b56e648f2fdcebb96f0282e9b6056ac8ea56ce787f69e2e4588e3e3d',
    ('bloodstock-open-air', '2025-08-07', '2025-08-10') +
    ('https://bloodstock.uk.com/events/boa-2025/history',):
        'a5cdd7ca5595c6a6c51935305ee15401cc4a3d5e5dde52b611edd26759fb4f47',
    ('bloodstock-open-air', '2026-08-06', '2026-08-09') +
    ('https://bloodstock.uk.com/events/boa-2026/history',):
        'f70a241d81f00668c9ced2b6cf41e3e8723b41186d1b8802292b4d5f63ec28ba',
}
# These immutable artifacts already verify the complete input (including
# lineup, provenance and cancellations). Pin each output edition's date/source
# separately so the admission projection can validate persisted observations.
ARTIFACT_EDITIONS = {
    'obsceneExtremeHistoricalResearch': frozenset({
        ('obscene-extreme', '1999-07-02', '1999-07-03',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2000-07-07', '2000-07-08',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2001-07-06', '2001-07-07',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2002-07-11', '2002-07-13',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2003-07-10', '2003-07-12',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2004-07-08', '2004-07-10',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2005-07-07', '2005-07-09',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2006-07-13', '2006-07-15',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2007-07-05', '2007-07-07',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2008-07-10', '2008-07-12',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2009-07-16', '2009-07-18',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2010-07-15', '2010-07-17',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2011-07-07', '2011-07-09',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2012-07-11', '2012-07-14',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2013-07-03', '2013-07-07',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2014-07-16', '2014-07-20',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2015-07-08', '2015-07-12',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2016-07-13', '2016-07-17',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2017-07-05', '2017-07-09',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2018-07-18', '2018-07-22',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2019-07-03', '2019-07-07',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2021-07-14', '2021-07-17',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2022-07-13', '2022-07-17',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2023-07-05', '2023-07-09',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2024-07-03', '2024-07-07',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2025-07-09', '2025-07-13',
         'https://www.obsceneextreme.cz/en/bands/history'),
        ('obscene-extreme', '2026-07-01', '2026-07-05',
         'https://www.obsceneextreme.cz/en/bands/history'),
    }),
    'partySanHistoricalResearch': frozenset({
        ('party-san', '1998-08-28', '1998-08-29',
         'https://www.party-san.de/en/history/1996-2004'),
        ('party-san', '1999-08-20', '1999-08-21',
         'https://www.party-san.de/en/history/1996-2004'),
        ('party-san', '2000-08-10', '2000-08-12',
         'https://www.party-san.de/en/history/1996-2004'),
        ('party-san', '2001-08-09', '2001-08-11',
         'https://www.party-san.de/en/history/1996-2004'),
        ('party-san', '2002-08-08', '2002-08-10',
         'https://www.party-san.de/en/history/1996-2004'),
        ('party-san', '2003-08-07', '2003-08-09',
         'https://www.party-san.de/en/history/1996-2004'),
        ('party-san', '2004-08-12', '2004-08-14',
         'https://www.party-san.de/en/history/1996-2004'),
        ('party-san', '2005-08-11', '2005-08-13',
         'https://www.party-san.de/history/2005/bands-2005/'),
        ('party-san', '2006-08-10', '2006-08-12',
         'https://www.party-san.de/history/2006/bands-2006/'),
        ('party-san', '2007-08-09', '2007-08-11',
         'https://www.party-san.de/history/2007/bands-2007/'),
        ('party-san', '2008-08-07', '2008-08-09',
         'https://www.party-san.de/history/2008/bands-2008/'),
        ('party-san', '2009-08-06', '2009-08-08',
         'https://www.party-san.de/history/2009/bands-2009/'),
        ('party-san', '2010-08-12', '2010-08-14',
         'https://www.party-san.de/history/2010/bands-2010/'),
        ('party-san', '2011-08-11', '2011-08-13',
         'https://www.party-san.de/history/2011/bands-2011/'),
        ('party-san', '2012-08-09', '2012-08-11',
         'https://www.party-san.de/history/2012/bands-2012/'),
        ('party-san', '2013-08-08', '2013-08-10',
         'https://www.party-san.de/history/2013/bands-2013/'),
        ('party-san', '2014-08-07', '2014-08-09',
         'https://www.party-san.de/history/2014/bands-2014/'),
        ('party-san', '2015-08-06', '2015-08-08',
         'https://www.party-san.de/history/2015/bands-2015/'),
        ('party-san', '2016-08-11', '2016-08-13',
         'https://www.party-san.de/history/2016/bands-2016/'),
        ('party-san', '2017-08-10', '2017-08-12',
         'https://www.party-san.de/history/2017/bands-2017/'),
        ('party-san', '2018-08-09', '2018-08-11',
         'https://www.party-san.de/history/2018/bands-2018/'),
        ('party-san', '2019-08-08', '2019-08-10',
         'https://www.party-san.de/history/2019/bands-2019/'),
        ('party-san', '2022-08-11', '2022-08-13',
         'https://www.party-san.de/history/2022/bands-2022/'),
        ('party-san', '2023-08-10', '2023-08-12',
         'https://www.party-san.de/history/2023/bands-2023/'),
        ('party-san', '2024-08-08', '2024-08-10',
         'https://www.party-san.de/history/2024/bands-2024/'),
        ('party-san', '2025-08-07', '2025-08-09',
         'https://www.party-san.de/history/bands-2025'),
        ('party-san', '2026-08-06', '2026-08-08',
         'https://www.party-san.de/history/2026/bands-2026/'),
    }),
    'marylandDeathfestHistoricalResearch': frozenset({
        ('maryland-deathfest', '2003-05-23', '2003-05-25',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2004-05-29', '2004-05-30',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2005-05-28', '2005-05-29',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2006-05-27', '2006-05-28',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2007-05-26', '2007-05-27',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2008-05-23', '2008-05-25',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2009-05-22', '2009-05-24',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2010-05-27', '2010-05-30',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2011-05-26', '2011-05-29',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2012-05-24', '2012-05-27',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2013-05-23', '2013-05-26',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2014-05-22', '2014-05-25',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2015-05-21', '2015-05-24',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2016-05-26', '2016-05-29',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2017-05-25', '2017-05-28',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2018-05-24', '2018-05-27',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2019-05-23', '2019-05-26',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2022-05-26', '2022-05-29',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2024-05-23', '2024-05-26',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2025-05-21', '2025-05-25',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
        ('maryland-deathfest', '2026-05-21', '2026-05-24',
         'https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest'),
    }),
}
ARTIFACT_OBSERVATIONS = frozenset().union(*ARTIFACT_EDITIONS.values())
SPECIALIZED_FESTIVALS = frozenset(key[0] for key in (*REVIEWED_EDITIONS, *ARTIFACT_OBSERVATIONS))


def _key(row):
    fields = tuple(row.get(field) for field in ("slug", "startDate", "endDate", "source"))
    return fields if all(isinstance(value, str) for value in fields) else None


def reviewed_observation(row):
    """Check that the stored observation belongs to a reviewed edition."""
    return (isinstance(row, dict) and row.get("performanceVerified") is False
            and (_key(row) in REVIEWED_EDITIONS or _key(row) in ARTIFACT_OBSERVATIONS))


def observations(archive, today):
    """Only exact reviewed rows may confer scope; use the normal date filters."""
    if archive is None:
        return
    from automation.concerts.festival_music_encyclopedia import archive_observations
    rows = archive.get("knownFestivals", [])
    if not isinstance(rows, list) or len(rows) > 5000:
        raise ValueError("Invalid archive for specialized editorial review")
    reviewed = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = _key(row)
        if key not in REVIEWED_EDITIONS:
            continue
        digest = hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False,
            separators=(",", ":")).encode("utf-8")).hexdigest()
        if digest == REVIEWED_EDITIONS[key]:
            reviewed.append(row)
    yield from archive_observations({"schema": 2, "knownFestivals": reviewed}, today)

    # A generic knownFestivals row cannot impersonate an approved artifact.
    # Only the existing immutable validators open these three streams.
    from automation.concerts import (
        music_obscene_extreme_historical_nominations as obscene,
        music_party_san_historical_nominations as party,
        music_maryland_deathfest_historical_nominations as maryland,
    )
    for module in (obscene, party, maryland):
        if module.FIELD not in archive:
            continue
        editions = module.review_artifact(archive[module.FIELD])
        if ({_key(row) for row in editions} != ARTIFACT_EDITIONS[module.FIELD]
                or len(editions) != len(ARTIFACT_EDITIONS[module.FIELD])):
            raise ValueError("Changed specialized festival editorial edition inventory")
        yield from archive_observations({"schema": 2, "knownFestivals": editions}, today)
