# Historical admission backlog — 2027-01-01

Read-only replay of the current committed historical corpus and admission
rules, pinned to public main `59918975e5468ed28ce2f5d001e62c49107e74e4`.
The historical inputs and the relevant validator files were checked against
their Git blob IDs (37 files). No production cycle, external request,
public event edit or approval was performed.

| Measure | 2026-12-30 merged rules | 2027-01-01 merged rules |
|---|---:|---:|
| Historical festivals | 159 | 159 |
| Historical references | 7406 | 7406 |
| Historical references admitted | 4523 | 5651 |
| Historical references pending | 2883 | 1755 |
| Manual admissions outside historical names | 4 | 4 |
| Editorial references in this offline corpus | 4527 | 5655 |

The change is 1128 additional normalized editorial references, not 1128
authenticated external identities or a measured private production write.
The separately committed manual editorial profile file has 53 validated
profiles: 53 genres, 49 countries, 34 official names, 28 cities and 5
official websites. This is not a full enrichment coverage count.

| Festival | Recorded | Admitted | Pending |
|---|---:|---:|---:|
| Wacken | 2107 | 1500 | 607 |
| Brutal Assault | 1252 | 1026 | 226 |
| Summer Breeze | 1223 | 1136 | 87 |
| Graspop | 890 | 847 | 43 |
| Hellfest | 1609 | 1598 | 11 |
| Motocultor | 808 | 806 | 2 |
| Bloodstock | 881 | 881 | 0 |
| Maryland Deathfest | 861 | 861 | 0 |
| Obscene Extreme | 943 | 943 | 0 |
| Party.San | 683 | 683 | 0 |

## Distinct review opportunities

The new audit field `reviewPriority` greedily chooses the largest remaining
set of pending normalized references, breaking ties by festival slug.
It discounts overlap with earlier proposed review work. It does not assert
that any proposed review will succeed, that a reference is a unique resolved
artist, or that a festival or admission has been validated.

| Festival | Marginal pending | Cumulative |
|---|---:|---:|
| Wacken | 607 | 607 |
| Brutal Assault | 224 | 831 |
| Summer Breeze | 73 | 904 |
| Graspop | 38 | 942 |
| Rond dans l'carré | 23 | 965 |
| Mordorfest | 19 | 984 |
| Fertois Metal Fest | 17 | 1001 |
| Rise Fall | 17 | 1018 |

The four leading archives cover 942 distinct pending references (53.7%).
Smaller festivals are therefore essential to the remaining coverage; Party.San
can still discover *unrecorded* historical names, independent of this audit.

The plan covers all 1755 pending references with 148 festivals contributing
marginal opportunities. The plan is read-only and not a network queue; it
does not change source authorization, request budgets or editorial gates.

Reproduce from a checkout including the new audit output:
```sh
python -m scripts.music_historical_admission_audit --ref HEAD --as-of 2027-01-01
```
