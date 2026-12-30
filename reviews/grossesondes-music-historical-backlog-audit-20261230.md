# Historical admission backlog — 2026-12-30

Read-only replay of the archived artist corpus, including the 173 baseline historical festival rows, the reviewed supplement and all 13 pinned historical research artifacts (five Hellfest/Motocultor and eight other artifact files). Source main: f7cb9a1f786eff806a59ca1b5bf5eb7d5cf8d223. Staged Wacken comparison: 5a703910d2b348a7857c721e467193a6969c27b0 (#1748 and #1749). The audit reuses the same archive validators, normalized reference keys and editorial membership gates; it does not query any network, change the public archive or trigger production.

| Measure | Merged rules | With staged Wacken |
|---|---:|---:|
| Historical festivals | 159 | 159 |
| Historical references | 7406 | 7406 |
| Historical references admitted | 4523 | 4586 |
| Historical references pending | 2883 | 2820 |
| Manual admissions outside historical names | 4 | 4 |
| Total editorial references in this offline corpus | 4527 | 4590 |

| Festival | Recorded | Admitted with staged rules | Pending with staged rules |
|---|---:|---:|---:|
| Wacken | 2107 | 888 | 1219 |
| Brutal Assault | 1252 | 775 | 477 |
| Summer Breeze | 1223 | 802 | 421 |
| Graspop | 890 | 844 | 46 |
| Motocultor | 808 | 778 | 30 |
| Hellfest | 1609 | 1597 | 12 |
| Bloodstock | 881 | 881 | 0 |
| Maryland Deathfest | 861 | 861 | 0 |
| Obscene Extreme | 943 | 943 | 0 |
| Party.San | 683 | 683 | 0 |

Festival rows overlap; do not sum them to calculate unique pending names. Wacken, Brutal Assault and Summer Breeze account together for 1944 distinct pending references (2007 on merged rules). A pending reference is a nomination, not established membership; filtered cancellations, malformed/non-musical labels and withheld raw artifact entries are not counted. Ordinary festival rows still need the existing editorial provenance gate. Identity resolution and production persistence remain separate. The audit makes no assertion about future event eligibility or performance.

Reproduce from a local checkout, read-only:
```sh
python -m scripts.music_historical_admission_audit --ref HEAD --as-of 2026-12-30
```
The report contains exact dated source observations per pending normalized reference and zero proposed approvals. The committed snapshot is an offline measurement, not a production persistence count or a full audit of unrecorded historical editions.
