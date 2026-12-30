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
SPECIALIZED_FESTIVALS = frozenset(key[0] for key in REVIEWED_EDITIONS)


def _key(row):
    fields = tuple(row.get(field) for field in ("slug", "startDate", "endDate", "source"))
    return fields if all(isinstance(value, str) for value in fields) else None


def reviewed_observation(row):
    """Check that the stored observation belongs to a reviewed edition."""
    return (isinstance(row, dict) and row.get("performanceVerified") is False
            and _key(row) in REVIEWED_EDITIONS)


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
