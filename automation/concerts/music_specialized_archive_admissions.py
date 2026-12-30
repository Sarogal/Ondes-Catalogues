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
    # Wacken 2018/2024: dated bill corroborated by the retrospective rosters.
    ('wacken-open-air', '2018-08-02', '2018-08-04') +
    ('https://rot.brainscorch.net/?c=RunningOrder&f=66&t=default',):
        '1ff21af60c96550a9217622cc01de1425a273e1a650a0028ac08f3d367dcb30e',
    ('wacken-open-air', '2018-08-02', '2018-08-04') +
    ('https://www.wacken.com/en/news-details/running-order-update-new-acts-for-woa-2018/',):
        'f7129e9e9516b28b7b538dedc3d120f9a151150e1672a3eb6e29fc402486e892',
    ('wacken-open-air', '2024-07-31', '2024-08-03') +
    ('https://www.wacken.com/en/news-details/heavy-easter-new-bands-for-woa-2024/',):
        '100ca40a207f40a4380d992e1d46da9e88171d3a524386c428360a58f28b4794',
    ('wacken-open-air', '2024-07-31', '2024-08-03') +
    ('https://www.wacken.com/en/news-details/something-sweet-for-you-sweeties-on-valentines-day-were-announcing-the-next-acts-for-2024/',):
        '748ce6cde428f4b82dd5d7287ca6d8d513e82e74644bc98473d97708931ba7f0',
    # Wacken 2025: official dated announcements and retrospective roster intersection.
    ('wacken-open-air', '2025-07-30', '2025-08-02') +
    ('https://www.wacken.com/en/news-details/of-lutes-bagpipes-and-old-folklore-the-program-of-the-wackinger-stage-2025/',):
        'e374abf68e7d8af3fdcaf4131e3fedd975f4b7dd89853bb09f8de87b66fd155a',
    ('wacken-open-air', '2025-07-30', '2025-08-02') +
    ('https://www.wacken.com/en/news-details/welcome-to-the-jungle-a-trip-to-the-wacken-church-and-so-much-more/',):
        'f8a964c0fc7bf99cc299cf8477ef438b9fb6a9e63494d8cc11262840cfd758f7',
    ('wacken-open-air', '2025-07-30', '2025-08-02') +
    ('https://www.wacken.com/en/news-details/from-the-wasteland-at-full-speed-into-the-middle-ages-a-fiery-side-program/',):
        '66fd1ee8c6e4d9c681d3a6491258038e82b549550b6d93227705c037aec70d48',
    ('wacken-open-air', '2025-07-30', '2025-08-02') +
    ('https://www.wacken.com/en/news-details/the-woa-x-mas-calendar-2024-the-bands-of-the-2nd-of-advent/',):
        'dc9fd65c4a7aa9620cc3806ed7e2d2a06bf23bde794f0429b5255b7dfcef3441',
    ('wacken-open-air', '2025-07-30', '2025-08-02') +
    ('https://www.wacken.com/en/news-details/the-1st-of-advent-brings-you-the-first-10-bands-of-the-woa-x-mas-calendar-2024/',):
        'c4f04cbfdd462dc5c3e9a7dddbceb66837babb4b3dc98b8aedd865d028f747c2',
    ('wacken-open-air', '2025-07-30', '2025-08-02') +
    ('https://www.wacken.com/en/news-details/wacken-open-air-2025-all-info-regarding-the-pre-sale/',):
        'fd412e59f205b628fe9d89a7297c5b846fe47efd5c0b6fcbd2a7bcf89a02e775',
    ('wacken-open-air', '2025-07-30', '2025-08-02') +
    ('https://www.wacken.com/en/news-details/the-finale-of-the-woa-x-mas-calendar-2024-on-christmas-eve/',):
        '4df5b2d49e924aed4879037977391d3b7497ea3d4cb4d0f6a0daf2a620b4e56c',
    # Wacken 2026: official announcements and band pages, corroborated by the retrospective roster.
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/en/news-details/party-on-the-first-35-bands-for-woa-2026/',):
        '4235a794c5fe442b7d96c3e034c0b12a3e0b137927ca4f8ebafbf817875842e4',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://s.wacken.com/en/news-details/55-additional-bands-for-wacken-open-air-2026/',):
        'dcc7fd841a26b63e04069e97ddd81d6825361c4a4b0feb6246966b0ee7083c33',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/de/news-details/49-neue-bands-fuer-das-woa-2026/',):
        'b2454d4316a1d24edb9ab5b2069c66c495f496b97421b346fb1be66095c27028',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/en/news-details/lets-get-wasted-the-wasted-wednesday-at-woa-2026/',):
        'b7e290c3a86fac1b6b81052bba673d0d4f96c523fd6b51ce8dec6fcbc1ad1bd0',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/en/news-infos/news-details/woa-2026-ten-more-metal-battle-bands-for-the-holy-ground/',):
        'de69e71f10252c2ea2c5ed8861e4da2f7613ee3fd02579a7fddf53a0969b7c89',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/en/news-infos/news-details/more-bands-for-the-holy-ground/',):
        '65a3d42df14aa48dd40ad5d1dc55a6fcde796782e0d1a68bd6bb868b2a1a7c53',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/en/news-infos/news-details/the-wasteland-wackinger-village-program-at-woa-2026/',):
        'afdddc7ba2fb4708f0a1a66fb9d3d10fd203dd7fec304231937c361e0eed8a06',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/de/2026/line-up/bands/band/megalive-a-tribute-to-megadeth/',):
        'b8528ab6bf784cd7004eaea528bce4be215bcfede83568a09d3620646dffbc56',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/de/2026/line-up/bands/band/mother-a-tribute-to-danzig/',):
        'a5937f72da93f57e230c04150723e7d136c187ee78d2d6c398173f472fe26fe1',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/de/2026/line-up/bands/band/doc-burner/',):
        '6e2b43d7948e5d038f77e2d1214a2bba7d09b6a84f16e5a12df4b67990ebb595',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/de/2026/line-up/bands/band/ragetrack-a-tribute-to-rage-against-the-machine/',):
        '30b9101300862127df7e5a004037308e9baa8b2a1faf8db97c8851a3100792f4',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/de/2026/line-up/bands/band/ozzyfied-a-tribute-to-ozzy-osbourne/',):
        '4aa96eb95721c322d4a4b5d947dbc8b52faaa77ba09a4cc6fc2a000597b97d6c',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/en/news-infos/news-details/welcome-to-the-jungle-2026/',):
        '518c3eb9e6b3c1fc8dc59643f5541873af2217acc8cba9e9ad786b573f88aafe',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.wacken.com/en/news-details/the-lgh-line-up-2026-and-a-great-special-guest/',):
        '6c7f517f749b223a9c652bcc342e407a614b84536c51a0f3a8fe27faaad9fba6',
    # Wacken Metal Battle: retrospective international final roster intersections.
    ('wacken-open-air', '2004-08-05', '2004-08-07') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        '77bf6f98da1a4a4d668b559f7f9e62cfe606b7225e2b6fd155c0f75d0719599f',
    ('wacken-open-air', '2007-08-02', '2007-08-04') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        'bc2eabeec39e2cf35c6a5a2f5788f2d72f20f37831be3433b36d8cdd6544b387',
    ('wacken-open-air', '2010-08-05', '2010-08-07') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        '4c57d4b9dc26f32d4f6fa23c571a6887cd8008f1f96087455d8614640da9fc1e',
    ('wacken-open-air', '2011-08-04', '2011-08-06') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        '810664d87a9e95074d7fd61e2669cbe3333659117b76e235ce5db50a0c80b35b',
    ('wacken-open-air', '2012-08-02', '2012-08-04') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        'd5a0b535c5d09aab8daaa07a948fb87b13873c9928dfeb4bb74ee4248f551892',
    ('wacken-open-air', '2013-08-01', '2013-08-03') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        'eee888f17b6a1c1111b7cf52232a55a2aa23e4c5322fd122c6f38630bb38541c',
    ('wacken-open-air', '2014-07-31', '2014-08-02') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        'aac08c9f00aef4d51fcebbd671c771ac060ee79e6cdab5a3d71ebcd22a8fa7e3',
    ('wacken-open-air', '2015-07-30', '2015-08-01') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        '85afe55b6982534342e537a4fb21f830df125baf6091071d5986615608f55f60',
    ('wacken-open-air', '2016-08-04', '2016-08-06') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        '28245ca394b9edada8fa2b9b1fd34cf3eefd686582659ff159a28137aac5e491',
    ('wacken-open-air', '2017-08-03', '2017-08-05') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        '78d8f6817bd1a2d68bd5c49c76469e99441a5574d0e0b2a67a81a37a13def027',
    ('wacken-open-air', '2018-08-02', '2018-08-04') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        'cfed4e63a5201085fac0b275e0b1c72df6b0a1e93b167b9d0f62f6de9e72fe9e',
    ('wacken-open-air', '2022-08-03', '2022-08-07') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        'ee2cc19bcf8c1a75601d6883052cad8cf1b8b19385e35c0a4398a97b0b5ebec0',
    ('wacken-open-air', '2023-08-02', '2023-08-05') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        '20dcbac30cbba0908ce16b7ad3ff6c34ed45d664dbbf679ad91c62b67e14664d',
    ('wacken-open-air', '2024-07-31', '2024-08-03') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        'deab3b755e4f24322b73754802f264913be63a7482a5c18413370e8529e9886b',
    ('wacken-open-air', '2025-07-30', '2025-08-02') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        '568ed3a207f85e42343e0c176de13eb6f98724accd41e23a008ce59755a269b4',
    ('wacken-open-air', '2026-07-29', '2026-08-01') +
    ('https://www.metal-battle.com/line-up/?ba_view=list',):
        '3f3247b854be4f7c38a60cf276d064fec6c4dc0bb1962340f331a9e5aa31932d',
    # Brutal Assault: historical contemporary programs and announcements (2002–2008).
    ('brutal-assault', '2002-08-23', '2002-08-24') +
    ('https://www.incipitum.sk/koncerty_arch_2002.htm',):
        'e9bf0491e9b1918284ed542569b076619d247dff9bf8accc16f19d877b72a487',
    ('brutal-assault', '2003-08-07', '2003-08-09') +
    ('https://www.marastmusic.com/clanky/brutal-assault-no.-8-klid-pred-bouri',):
        'aa424d53ed74feb276406b0ea58418253fbd35851d55f175057453c595107498',
    ('brutal-assault', '2004-08-05', '2004-08-07') +
    ('https://www.incipitum.sk/ohlasy_2004.htm',):
        '118852b57989bea45d4c9f62ef0424c095c11c630345c466b5d1333cf776d8a1',
    ('brutal-assault', '2005-08-11', '2005-08-13') +
    ('https://www.incipitum.sk/koncerty_arch_2005.htm',):
        '37b9ac1b02f52f1fdb1e038a1741624f5d34903fae3503b7ec56346cf92bf001',
    ('brutal-assault', '2006-08-10', '2006-08-12') +
    ('https://www.metalopolis.net/Articles/2947/BRUTAL-ASSAULT-Metalopolis-guide/',):
        '3ef6e270f9c3c5189cbb10e972b7e3f3f75f15d050624b1dd01281591b109ffa',
    ('brutal-assault', '2007-08-09', '2007-08-11') +
    ('https://www.fobiazine.net/news_detail/2792/casovy-harmonogram-pro-brutal-assault-festival-vol-12-aktualizovano-31-07-2007',):
        '475da68b87e4c41b06311809b0e2fbc897bd260c981cc9a969ab8b3dba438231',
    ('brutal-assault', '2008-08-14', '2008-08-16') +
    ('https://www.incipitum.sk/koncerty_arch_2008.htm',):
        '59d7ee34c154181114e34a05b641a9e07aa1d5e2b5bbb74c136b04c03bd61ac7',
    # Brutal Assault: historical press releases and dated organizer material (2009–2016).
    ('brutal-assault', '2009-08-06', '2009-08-08') +
    ('https://www.rockmetal.pl/wiesci.html?news_id=16994_Przygotowania_do__Brutal_Assault__nabieraja_tempa',):
        'c88b3fee22d9e4433b05c5f88f01ae03e425ed915de56f4afb28a9a0c76cd18e',
    ('brutal-assault', '2010-08-12', '2010-08-14') +
    ('https://www.rockmetal.pl/wiesci.html?news_id=18881_Plan_godzinowy__Brutal_Assault_2010_',):
        'a18f9cca6d5fa6d4345425d02dbcdaf0892f09de6eaf1273fbda14d0ca5d1fbf',
    ('brutal-assault', '2011-08-11', '2011-08-13') +
    ('https://festivaly.poslouchej.net/festival20632-BRUTAL-ASSAULT.html',):
        'c815fd1f8a353f547732366837add7447407c5e116ad2be65f84861086502cbb',
    ('brutal-assault', '2012-08-08', '2012-08-11') +
    ('https://www.metalcentre.com/2012/07/brutal-assault-vol-17-9240/',):
        'cca3f799a8400084705ed90fc9dd176eac1891b144db8b1f4d0f26e9ef59367f',
    ('brutal-assault', '2013-08-07', '2013-08-10') +
    ('https://www.metal.de/news/brutal-assault-bandnachschlag-fuer-2013-54034/',):
        '0fcd045c11bacaa207bad15fc6dcb79f634696905981d4b9e1c1063229c7ee95',
    ('brutal-assault', '2014-08-06', '2014-08-09') +
    ('https://www.youtube.com/watch?v=SW3BEonoVjs',):
        '8649551c923c997f3da63a43c5923f78d43d1a6a47ff02645930b39ebbb9f05e',
    ('brutal-assault', '2015-08-05', '2015-08-08') +
    ('https://hardforce.com/actu/12850/brutal-assault-2015-programme-complet/',):
        '23e91e270fa0e5496d37dcd5fc001227f4b7ec0d6c1879dcfb46466285ba7c27',
    ('brutal-assault', '2016-08-10', '2016-08-13') +
    ('https://www.rockmetal.pl/wiesci.html?news_id=27821_Ufomammut_i_Raised_Fist_na__Brutal_Assault_2016_',):
        '7b4cc9c80bd261edeef6d95e452cffb320ce4ac954010543ff2a7db574dd86f2',
    # Brutal Assault: dated organizer announcements and archived organizer posters.
    ('brutal-assault', '2017-08-09', '2017-08-12') +
    ('https://www.shootmeagain.com/readnews/54931_brutalassaultfestivalsortiedurunningorder',):
        'f894700668e42cd57fb4c130444f401981e09af9d19b989d20f6ca0801acd968',
    ('brutal-assault', '2018-08-08', '2018-08-11') +
    ('https://antichristmagazine.com/brutal-assault-2018-bands-allocation-for-festival-days/',):
        '4bd783621413f43c8ca99a02d641753c3e766d90db40711306e0cc2311be57a7',
    ('brutal-assault', '2019-08-07', '2019-08-10') +
    ('https://brutalassault.cz/en/a/96/line-up-changes',):
        '52c4663bf1b7e20a3e53efe7bf9a0dc045ed8a216b9cfd4e00357b723df81764',
    ('brutal-assault', '2022-08-09', '2022-08-13') +
    ('https://brutalassault.cz/en/a/329/line-up-is-complete-running-order-for-2022',):
        '624ef4e8439097ca61463b1be15ccd6ce9c8feb4283ee52ea5846a7e45ae0930',
    ('brutal-assault', '2024-08-07', '2024-08-10') +
    ('https://brutalassault.cz/en/a/509/come-to-a-brutal-inspection-come-to-brutal-assault-for-one-day',):
        '0339352ae45d2c97166437e372342d683d263f5b9c3f7e804f59177b813b51e4',
    ('brutal-assault', '2025-08-06', '2025-08-09') +
    ('https://brutalassault.cz/cs/a/633/running-order-festivalu-je-zde',):
        '4e2d586c3e70c2544c1dd66a2bbd806f7944279071297a48de7b075dd8b77507',
    # Brutal Assault 2023: organizer lineup intersected with immutable research.
    ('brutal-assault', '2023-08-09', '2023-08-12') +
    ('https://brutalassault.cz/en/a/416/kal-stage-has-line-up-brutal-is-complete',):
        '1eb30c5d48361f539634beec210adba0920a050acf0f347bff0ec900aba9b4b9',
    # Wacken: additional dated programs, preserving earlier pinned evidence.
    ('wacken-open-air', '2000-08-04', '2000-08-05') +
    ('https://www.metal.de/news/wacken-open-air-was-fuer-eine-running-order-15099/',):
        '844970e1897b14eb02bf9c51b647b70326772e1ccc525fe72d52e6e000145d82',
    ('wacken-open-air', '2010-08-05', '2010-08-07') +
    ('https://www.wacken.com/fileadmin/user_upload/news_import/WOA_2010-08-05.pdf',):
        '931a5c09cdfe246497e0c73e6abe203cf6df41992d22cf45dd084a3536f81ddc',
    ('wacken-open-air', '2023-08-02', '2023-08-05') +
    ('https://united.wacken.com/pdf/Wacken_Open_Air_2023_ENG_smaller.pdf',):
        '9526a1f0c19109091fd4e4d6b2c25819ccf9df27ff6a9809af28b6c57523fad6',
    # Wacken: dated official poster intersections (partial, readable labels only).
    ('wacken-open-air', '1991-08-23', '1991-08-24') +
    ('https://www.wacken.com/fileadmin/_processed_/9/6/csm_woa_1991_0ff1ae8bb0.jpg',):
        'a952c6e8decca4adc680da8949cb5c5f54c1cab65644ec435403b5ad8d456c6b',
    ('wacken-open-air', '1993-08-20', '1993-08-22') +
    ('https://www.wacken.com/fileadmin/_processed_/9/f/csm_woa_1993_371ca3c3c7.jpg',):
        '7dc1995d8257192a5245e25ddb851bfbb4520603497493918cbb90afa9c19447',
    ('wacken-open-air', '1994-08-19', '1994-08-20') +
    ('https://www.wacken.com/fileadmin/_processed_/1/0/csm_woa_1994_0f9ac24279.jpg',):
        'd12604cd8bffb848983f9d0a875aa9e744ebbdc4ece4dfab33032aa9bcffb3b1',
    ('wacken-open-air', '1996-08-09', '1996-08-10') +
    ('https://www.wacken.com/fileadmin/_processed_/a/f/csm_woa_1996_b5eb489f40.jpg',):
        '20a125767bc0a5e8d0ba482e61e05b874386532d393cb03c3dfa39d5d17959e8',
    ('wacken-open-air', '1997-08-08', '1997-08-09') +
    ('https://www.wacken.com/fileadmin/_processed_/1/a/csm_woa_1997_5b6e99acf8.jpg',):
        'a387226b1383c70c8c3eaeca91a3c1cc12d5ae47ee603522916e4df5e73f2f8a',
    ('wacken-open-air', '1998-08-07', '1998-08-08') +
    ('https://www.wacken.com/fileadmin/_processed_/0/b/csm_woa_1998_cd36870979.jpg',):
        'ac690339a7dcabf2181c4fff5e1af75b596da996d5ec291443aa1a4cfb94a7c1',
    ('wacken-open-air', '1999-08-06', '1999-08-07') +
    ('https://www.wacken.com/fileadmin/_processed_/1/1/csm_woa_1999_3b04b101ed.jpg',):
        '7014e2fba2b93f968101faacda761dda25155977118fb3154e1d77ad7ed78d67',
    ('wacken-open-air', '2001-08-02', '2001-08-04') +
    ('https://www.wacken.com/fileadmin/_processed_/e/3/csm_woa_2001_b2d6d4b44f.jpg',):
        '0b39c2231f3fd876dcb1f17803f1c838636e70a7d95becfb2394fbdba477f550',
    ('wacken-open-air', '2002-08-01', '2002-08-03') +
    ('https://www.wacken.com/fileadmin/_processed_/3/a/csm_woa_2002_78c48b4422.jpg',):
        'da90f15bd0ea59c45407afb4390f79f220981d11e1e8b95c49ab1e6588ce3a4f',
    ('wacken-open-air', '2003-07-31', '2003-08-02') +
    ('https://www.wacken.com/fileadmin/_processed_/1/0/csm_woa_2003_59a96caec0.jpg',):
        'b57f16ca9f2ecdb8d34ed29391d47306f7d13f62a9b04e0dfdc5a0c1f78b53ad',
    ('wacken-open-air', '2004-08-05', '2004-08-07') +
    ('https://www.wacken.com/fileadmin/_processed_/d/0/csm_woa_2004_acd1b9096f.jpg',):
        '8e68b07b4f5d2f91177dac0b1c40bba75bb93650707a9342ef7f49a49a0bc8ce',
    ('wacken-open-air', '2005-08-04', '2005-08-06') +
    ('https://www.wacken.com/fileadmin/_processed_/e/9/csm_woa_2005_9851f8ee47.jpg',):
        '5c5015a3bd736f8cf5f2a2c3582bfe319df472ee9f95be69cccf26b53a56cda9',
    ('wacken-open-air', '2006-08-03', '2006-08-05') +
    ('https://www.wacken.com/fileadmin/_processed_/6/e/csm_woa_2006_8a78836bee.jpg',):
        'fb83f23b5341b32983bbd050f9b6938788813febeecefb3aca754c3306310dda',
    ('wacken-open-air', '2007-08-02', '2007-08-04') +
    ('https://www.wacken.com/fileadmin/_processed_/8/6/csm_woa_2007_3cb3597e5e.jpg',):
        '55e4cf05850d227e69f9e537cec8ab8fe68a878099ee17a02730c07fe7b61a4c',
    ('wacken-open-air', '2008-07-31', '2008-08-02') +
    ('https://www.wacken.com/fileadmin/_processed_/9/7/csm_woa_2008_6d942a7fc9.jpg',):
        '3a579e42419c94cb742f10c52fdc029980ecb832a33cb4bca58bf3f6c910f1fb',
    ('wacken-open-air', '2009-07-30', '2009-08-01') +
    ('https://www.wacken.com/fileadmin/_processed_/e/d/csm_woa_2009_1bf3a6755f.jpg',):
        'ced6fd01bfd017353924a8e6d14e67f8869ec59b8b09f3d7c48ec5f3cf3faad5',
    ('wacken-open-air', '2012-08-02', '2012-08-04') +
    ('https://www.wacken.com/fileadmin/_processed_/c/0/csm_woa_2012_f24a0a541e.jpg',):
        '2fb1c9eb2dc669c5497ff77c1692e2a923111554e95cb728bfd77040b4eed0fe',
    ('wacken-open-air', '2013-08-01', '2013-08-03') +
    ('https://www.wacken.com/fileadmin/_processed_/8/3/csm_woa_2013_3c2f44bef0.jpg',):
        'f573f8f7d78733d151f279141c1b8b9dbea5d1b80e1b19b7fe1dfd348dec3928',
    ('wacken-open-air', '2014-07-31', '2014-08-02') +
    ('https://www.wacken.com/fileadmin/_processed_/0/2/csm_woa_2014_d210614db1.jpg',):
        '06fba51635118a2ef5c92f1a3e365e02c2d546d540d18a4e48fe51544a230ab1',
    ('wacken-open-air', '2015-07-30', '2015-08-01') +
    ('https://www.wacken.com/fileadmin/_processed_/0/2/csm_woa_2015_9a2e1c1887.jpg',):
        'bf6969ad8aa54bd5588f3488c2f8a5db7c2cd2ad5d7de17493106a2e2c0349e0',
    ('wacken-open-air', '2016-08-04', '2016-08-06') +
    ('https://www.wacken.com/fileadmin/_processed_/5/a/csm_woa_2016_6b5631c472.jpg',):
        '5ebffed9ef91e100c4e8f60cc9621f1e062711951a022af25c1b727f4d3b8eae',
    ('wacken-open-air', '2017-08-03', '2017-08-05') +
    ('https://www.wacken.com/fileadmin/_processed_/6/4/csm_woa_2017_99ee866e8e.jpg',):
        '4e948d2196d83de17596a6430a9a44119176de2b858d9c98ed73a0bd450d8752',
    ('wacken-open-air', '2018-08-02', '2018-08-04') +
    ('https://www.wacken.com/fileadmin/_processed_/5/7/csm_woa_2018_ff40f0c3dc.jpg',):
        '7cad47f29a75cbdd4314477e39ab8633927edb1b3af57dc05535d719c63ec961',
    ('wacken-open-air', '2023-08-02', '2023-08-05') +
    ('https://www.wacken.com/fileadmin/_processed_/1/6/csm_woa_2023_fddd225a02.jpg',):
        '464cb119a2cd76ddb44536c16fe7feb5851984336f7cccb0e91360bbdc660427',
    ('wacken-open-air', '2025-07-30', '2025-08-02') +
    ('https://www.wacken.com/fileadmin/_processed_/7/5/csm_woa_2025_51ddf2ff48.jpg',):
        '334c63f840fa7d4797f1e7a2a72516f35f8f34788d0a3eaa5de77d984b3f6c78',
    # Wacken 2019: bounded match within the archived edition dates.
    ('wacken-open-air', '2019-08-01', '2019-08-03') +
    ('https://www.wacken.com/fileadmin/user_upload/pdf/WOA2019-RunningOrder-Tage-20190724.pdf',):
        'bedd0303bc183ba6c84e966c6a2cf59e545205c5fe7a35441c2f0bc337f092b3',
    # Wacken: bounded intersections with the organizer’s dated running orders.
    ('wacken-open-air', '2022-08-03', '2022-08-07') +
    ('https://www.wacken.com/fileadmin/user_upload/pdf/WOA22_RunningOrder_SW.pdf',):
        '663d270e0771c556fe1134eefd6e5dcb6db813b0c4f0e903ef1ad22d6bb70933',
    ('wacken-open-air', '2024-07-31', '2024-08-03') +
    ('https://www.wacken.com/fileadmin/user_upload/pdf/woa_24_running-order_print_A3_240726.pdf',):
        'e369a8aa3edbfbba08109789a2bfbf7b0823108ce1cf5c54a46512d7af12dc2c',
    # Summer Breeze: 1999–2005 dated organizer gallery intersections.
    ('summer-breeze', '1999-07-02', '1999-07-03') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-1999/',):
        '71e97a01ce2cef2b225d0d786087a6ba6f8c26fbb36602a3e2f14873f85262d5',
    ('summer-breeze', '2000-08-24', '2000-08-26') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2000/',):
        'ac3be94aae14b2049133f331d6e612cfb27c0c25cbb49619cc6e2a9997861197',
    ('summer-breeze', '2001-08-23', '2001-08-25') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2001/',):
        '117ece71ee127046efa37b5d73c163d0da79a6bbaba06e16c3232769245b24a5',
    ('summer-breeze', '2002-08-22', '2002-08-24') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2002/',):
        '01017a4f09df05e9c234505a1fed3c272881040126c61f7c3c3601f70305f1aa',
    ('summer-breeze', '2003-08-21', '2003-08-23') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2003/',):
        'c0ea2f7419daabfdff162000c9bc23a079e7a594c563ef5c0dab2154eccf11f7',
    ('summer-breeze', '2004-08-19', '2004-08-21') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2004/',):
        'f0d06b24799dc295ffb900f9aa5bdf7cd025768f33a737fb3133e419fbc9551d',
    ('summer-breeze', '2005-08-18', '2005-08-20') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2005/',):
        '30a0e69ca310e4dfdce39c3b8f41e26880af7ffd00da58382f44feecde984b66',
    # Summer Breeze: 2006–2010 dated organizer gallery intersections.
    ('summer-breeze', '2006-08-17', '2006-08-19') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2006/',):
        '7f5f22dfbc5bb176bc77fdb782b7d7c856140b632a384a0123a0dda17601b34e',
    ('summer-breeze', '2007-08-16', '2007-08-18') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2007/',):
        '62766bbaa02a0ea91bc5b83f8927080b2e91b986369a1d08f6ffc633aad74aaa',
    ('summer-breeze', '2008-08-14', '2008-08-16') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2008/',):
        '09f10c6307e9cb3859c7b969eb0acbc2b1e1eb381b44f7425ab2277f2a0fad00',
    ('summer-breeze', '2009-08-13', '2009-08-15') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2009/',):
        'f08dc63ee3edec3bee21f03662c0081790c4821295856c9c5f901ff354e93168',
    ('summer-breeze', '2010-08-19', '2010-08-21') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2010/',):
        '8c401fc636b4b7e1f470b195a171540567f9de93937b707ea8e40f1db584fb13',
    # Summer Breeze: 2011–2013 dated organizer gallery intersections.
    ('summer-breeze', '2011-08-18', '2011-08-20') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2011/',):
        '4813e574faba9493148373820f96476b3bc90570a15874aabf11df25221e977b',
    ('summer-breeze', '2012-08-16', '2012-08-18') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2012/',):
        '9ea971f3bc76ae889fbb719d62fae1fa0cfac242e8fe3b185143e8bb7e637b75',
    ('summer-breeze', '2013-08-15', '2013-08-17') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2013/',):
        '80afc73ccab1965ca6c5dab9e13b73f9977112ad9fb730a0416e2b4bf115dda0',
    # Summer Breeze: 2014–2015 independently corroborated retrospective labels.
    ('summer-breeze', '2014-08-14', '2014-08-16') +
    ('https://www.summer-breeze.de/en/rueckblick/summer-breeze-2014/',):
        '64c7efe6854632d222d9505af9cf9d8c3af687a0474f1ab63b10da343d58bb37',
    ('summer-breeze', '2015-08-12', '2015-08-15') +
    ('https://www.summer-breeze.de/en/rueckblick/summer-breeze-2015/',):
        '158c51f5e59abcd9855a9816cd1ee2fa65fbe5528ecb361a39733b7cee835b95',
    # Summer Breeze: dated organizer retrospectives, strict intersection with frozen research.
    ('summer-breeze', '2016-08-17', '2016-08-20') +
    ('https://www.summer-breeze.de/en/rueckblick/summer-breeze-2016/',):
        '0610d52aaec4f1fe74ba6c49f239cc9339c9234285d9868cf318478b59402161',
    ('summer-breeze', '2017-08-16', '2017-08-19') +
    ('https://www.summer-breeze.de/en/rueckblick/summer-breeze-2017/',):
        'a896dc9c15fc54178b4d1962f691f9c542c6973522bb3a1b151a46cd0a2232f2',
    ('summer-breeze', '2018-08-15', '2018-08-18') +
    ('https://www.summer-breeze.de/en/rueckblick/summer-breeze-2018-208275/',):
        '72d9ac430e00a60f513671146eb565f6f6030a35bc787ecbd857fdad0e3bd773',
    # Summer Breeze: dated official gallery labels intersected with the pinned CC BY-SA source.
    ('summer-breeze', '2019-08-14', '2019-08-17') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2019/',):
        '42f29eec30b5194e694a0162123ec8847d55b10363e5edbee557920d60a4bb0c',
    ('summer-breeze', '2022-08-17', '2022-08-20') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2022/',):
        'd36c43756769f7fcea493e93f2dbeb4148459b167f847b731bab1bf26a0fb274',
    ('summer-breeze', '2023-08-16', '2023-08-19') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2023/',):
        '9bd40c1f17ebb2cdcd2f61e7cee272e24c38820d397d39793d857a6b711af905',
    ('summer-breeze', '2024-08-14', '2024-08-17') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2024/',):
        'e4482a8ab8c1db38478dd41becb8a63b974eb266a9f5a9c5fb267dd7a0061eb6',
    ('summer-breeze', '2025-08-13', '2025-08-16') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2025/',):
        '375e74a0aa27f5ae9d1599afdfb7600a21775991f6f54fc225f51b854821b6bb',
    ('summer-breeze', '2026-08-12', '2026-08-15') +
    ('https://www.summer-breeze.de/en/bilder/festival/summer-breeze-2026/',):
        '09997b7139d316b6745c1b2d28ff584bb05bdcc8ddd6c1c38d2d1ae475e4725b',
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
    # Graspop: strict exact-name intersection of the immutable reviewed
    # CC BY-SA historical artifact and the organizer's edition archives.
    ('graspop-metal-meeting', '1996-06-30', '1996-06-30') +
    ('https://www.graspop.be/en/history/1996',):
        '75c984e4720459e4f62a7640bea9e5f6ce1590babb997ee3745a5435d53af26d',
    ('graspop-metal-meeting', '1997-06-29', '1997-06-29') +
    ('https://www.graspop.be/en/history/1997',):
        '544e488591e48b15c5bf18a775a387f85b9eaa4da059e640bd61b7ee06271381',
    ('graspop-metal-meeting', '1998-06-28', '1998-06-28') +
    ('https://www.graspop.be/en/history/1998',):
        'f7778ccc1406ca7cb537189dff8205da64909476fe51e58c00b61c4e0974e214',
    ('graspop-metal-meeting', '1999-06-27', '1999-06-27') +
    ('https://www.graspop.be/en/history/1999',):
        'c8ec59c8b296cde774e62e612ef4b4dbf3c1898f94e29592e9fd2628db2aa3c1',
    ('graspop-metal-meeting', '2000-06-24', '2000-06-24') +
    ('https://www.graspop.be/en/history/2000',):
        '3eef75c9043464a6a70b99796587a6a55d3939e182208ed6f268ade04e902802',
    ('graspop-metal-meeting', '2001-06-22', '2001-06-23') +
    ('https://www.graspop.be/en/history/2001',):
        '30db3fef157417501e631ff234418cb63014ee2f94907b1997ecf0e1707de8ef',
    ('graspop-metal-meeting', '2002-07-05', '2002-07-06') +
    ('https://www.graspop.be/en/history/2002',):
        '2f447b2494b12b57af67ced3590bd0f1eca6c02f139dbae3ceca3e07096843c7',
    ('graspop-metal-meeting', '2003-07-04', '2003-07-05') +
    ('https://www.graspop.be/en/history/2003',):
        'fd67bd450f18a97d8e3b566ac29478240b3ea0fbf194e34881025e93ff5a6b82',
    ('graspop-metal-meeting', '2004-06-25', '2004-06-27') +
    ('https://www.graspop.be/en/history/2004',):
        '2c6132c89c44f68159fbdd3195cc54d756d4d2f85ef05e7871d1c85289e9f7be',
    ('graspop-metal-meeting', '2005-06-24', '2005-06-26') +
    ('https://www.graspop.be/en/history/2005',):
        'd64d4e6bb739f6bdb3c84ff1b7ee67855909f7555bdf8abd0df5ee55ccb3fc09',
    ('graspop-metal-meeting', '2006-06-23', '2006-06-25') +
    ('https://www.graspop.be/en/history/2006',):
        '64a5c8f42222dd3f61cb2e66ff5ae6a7b0e38dd0c515deff829c583795c179c3',
    ('graspop-metal-meeting', '2007-06-22', '2007-06-24') +
    ('https://www.graspop.be/en/history/2007',):
        '80132d94c4119a47fdae76bfc5119f2e9dcf88280e7b8496357d22654eb159d8',
    ('graspop-metal-meeting', '2008-06-27', '2008-06-29') +
    ('https://www.graspop.be/en/history/2008',):
        '7d6d586312a0534d53311ebd154855c615dcd8114a2bf05ef1211f629c5e5ae7',
    ('graspop-metal-meeting', '2009-06-26', '2009-06-28') +
    ('https://www.graspop.be/en/history/2009',):
        'e39ae5c086749c178800095cfaa4e30eb64b12993b04744c6eb9dd2abf43df7e',
    ('graspop-metal-meeting', '2010-06-25', '2010-06-27') +
    ('https://www.graspop.be/en/history/2010',):
        'fd960944193e6fe333575e8855deeb3a549390d6dbf11322f5a0a081e9714f81',
    ('graspop-metal-meeting', '2011-06-23', '2011-06-26') +
    ('https://www.graspop.be/en/history/2011',):
        'cefe8abb88509bdb1552442454067073a5d1210f39c644f08119133167db7ada',
    ('graspop-metal-meeting', '2012-06-21', '2012-06-24') +
    ('https://www.graspop.be/en/history/2012',):
        'e73e4cb75b2c679729941131e272ab9157f8bea5458c78d3e1157a49e1ae3cf4',
    ('graspop-metal-meeting', '2013-06-27', '2013-06-30') +
    ('https://www.graspop.be/en/history/2013',):
        '9fdcdf8d47ff87b99fe2602030ea1f0bf967ab0deb439d45a842e532bf00cf0f',
    ('graspop-metal-meeting', '2014-06-26', '2014-06-29') +
    ('https://www.graspop.be/en/history/2014',):
        'd4fb331591e33b6286ee7788ab350fc93b6d31960f30e4b48cccb164629866fb',
    ('graspop-metal-meeting', '2015-06-18', '2015-06-21') +
    ('https://www.graspop.be/en/history/2015',):
        'a40050fa6459582b0490f01ba4bba21de89e90ed01db406e243879586976ecde',
    ('graspop-metal-meeting', '2022-06-16', '2022-06-19') +
    ('https://www.graspop.be/en/history/2022',):
        '5c097e8b2afe2197c33f2881d2e9824c8352c3e7d05c0b547a4b45827d71614a',
    ('graspop-metal-meeting', '2023-06-15', '2023-06-18') +
    ('https://www.graspop.be/en/history/2023',):
        'bec04501a61edfee043458306dc05955949d2821f36cf8a6d4adf68cb5264f7e',
    ('graspop-metal-meeting', '2024-06-20', '2024-06-23') +
    ('https://www.graspop.be/en/history/2024',):
        'efeaea3588950dfc0a10686b0d760a22afda61b89e88c55ea6f2229124c26073',
    ('graspop-metal-meeting', '2025-06-19', '2025-06-22') +
    ('https://www.graspop.be/en/history/2025',):
        '53968b5f608066a1af559bb5b856e01b53396cf1e1a3b18f0fa21276500930db',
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


# Official archived baseline rows are research-only unless their complete row
# and explicitly selected names have been reviewed. Do not duplicate or edit
# the published history to apply a selective editorial decision.
# Motocultor 2026: original official program, corroborated by the published
# program and retrospective roster (see MUSIC_COMMON_ENCYCLOPEDIA.md).
REVIEWED_BASELINE_SUBSETS = {
    ('motocultor-festival', '2026-08-13', '2026-08-16', 'https://www.motocultor-festival.com/programmation-motocultor-2025-13-14-15-16-aout-2026-carhaix-29-bzh/'): (
        'efcb22b0e5b83592c71ad1ca0cf2068708b7bdfbb4f1ffa0f2304b5999eaa929',
        (
            'Komodrag & The Mounodor',
            'Pilori',
            'Gravity',
            'Hrafngrimr',
            'Ice Sealed Eyes',
            'Nawather',
            'Vansind',
            'Basaalt',
            'Bruit≤',
            'Hollow Jan',
            'Jetsex',
            'Les 3 Fromages',
            'Monde de Merde',
            'Múr',
            'Shady Fat Kats',
            'Sierra Veins',
            "Steve'n'Seagulls",
            'Coltaine',
            'Heavy // Hitter',
            'Holy Mother',
            'John Cxnnor',
            'Jools',
            'Les Hommes Crabes',
            'Modder',
            'Monkeys on Mars',
            'Pain Magazine',
        ),
    ),
}


def reviewed_observation(row):
    """Check that the stored observation belongs to a reviewed edition."""
    return (isinstance(row, dict) and row.get("performanceVerified") is False
            and (_key(row) in REVIEWED_EDITIONS or _key(row) in ARTIFACT_OBSERVATIONS))


def exact_reviewed_edition(row):
    """Authenticate the complete current review row, not just its provenance."""
    if not isinstance(row, dict):
        return False
    key = _key(row)
    if key not in REVIEWED_EDITIONS:
        return False
    digest = hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False,
        separators=(",", ":")).encode("utf-8")).hexdigest()
    return digest == REVIEWED_EDITIONS[key]


def independent_review_rows(previous, row):
    """A second source may coexist only if all complete rows are pinned."""
    return (bool(previous) and exact_reviewed_edition(row)
            and all(exact_reviewed_edition(prior) and
                    _key(prior)[:3] == _key(row)[:3] and
                    _key(prior)[3] != _key(row)[3] for prior in previous))


def reviewed_baseline_observations(archive, today):
    """Select only individually reviewed labels from a pinned baseline row.

    A changed public row stays discovery-only until a new explicit review.
    No source-domain or festival-slug wildcard can promote it.
    """
    if archive is None:
        return
    from automation.concerts.festival_music_encyclopedia import archive_observations
    rows = archive.get("knownFestivals", [])
    if not isinstance(rows, list) or len(rows) > 5000:
        raise ValueError("Invalid archive for baseline editorial review")
    for row in rows:
        if not isinstance(row, dict):
            continue
        review = REVIEWED_BASELINE_SUBSETS.get(_key(row))
        if review is None:
            continue
        digest, labels = review
        actual = hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False,
            separators=(",", ":")).encode("utf-8")).hexdigest()
        if actual != digest:
            continue
        if not set(labels) <= set(row["lineup"]):
            raise ValueError("Reviewed baseline labels missing")
        selected = dict(row, lineup=list(labels))
        yield from archive_observations({"schema": 2, "knownFestivals": [selected]}, today)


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
        if exact_reviewed_edition(row):
            reviewed.append(row)
    yield from archive_observations({"schema": 2, "knownFestivals": reviewed}, today)

    yield from reviewed_baseline_observations(archive, today)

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
