# Production radio — key and cutover controls

Status: preparation only. No production key, trust pin, publication ref or scheduler authorized by this document.

## Completed evidence

- V9 authenticated source: sequence 9, SHA256 08f25acfab1d8dd8617206939f50bb7d2c86d0e7f06d7ccaf064110db732ce67.
- Unsigned V10 candidate: SHA256 170386cc58f81e711e41f2526759a06693294e2226dfe115ce930a39ce5f1a5c, 588730 bytes.
- #46173280536: actual V10 bytes and artwork, ephemeral Ed25519 signature, local Git atomic CAS and recovery, 1002 tests.
- #46173285410: 753 general tests.
- 346/346 embedded legacy identities mapped; real Play upgrade remains a separate gate.

## Key ceremony (not yet authorized)

1. Review exact code revision and tests, then obtain explicit owner approval. Run `radio_production_key_prepare.py --prepare-production-key --backup <absolute-new-private-pem-path>` on owner workstation, NOT inside CI or chat. This only creates encrypted local backup and prints public values. On Windows choose a private directory outside Git and synced folders, check ACL. Use a unique passphrase, store separately; preserve backup in a second protected location. Never generate multiple candidate keys or send private material via chat.
2. Confirm raw public key base64, full SHA256 fingerprint and radio-prod-<first 24 hex> ID independently. Reject TEST and LAB identities. A public key is not publication approval.
3. Define dedicated reviewed production controller ref before creating environment policies. Proposed isolated environment names: radio-prod-signing, radio-prod-transport, radio-prod-readback. Exact branch restriction, no lab secret reuse. Only signing environment receives encrypted signing material and passphrase through owner-local stdin; no private key in argv, logs, artifact or repository. Use separate transport job token with contents write, reader token with contents read, and explicit repository/ref and CAS checks. No secret to collector or transport. First deployment requires explicit owner approval; unattended successor policy must be reviewed separately (do not silently remove review requirement).
4. Confirm production endpoint absent, newest accepted source still the one reviewed, and seed rights/identity decision. Existing rights gate is block-only. Technical validity and prior cache reuse do not establish permission. Resolve restricted or unverified assets explicitly before activation; a missing logo is safer than an unauthorized substitute. Requalify exact candidate after any changes.
5. First publish immutable objects/body, verify exact readback, then atomic pointer with explicit CAS. Independent reader verifies signature, SHA, lengths, all referenced image bytes, history, exact ref and deployment receipt. Retry only exact release. No production seed signed or transported until explicit cutover authorization.
6. Provide app owner public pin, approved revision, final sequence/hash/length, real readback and deployment receipts. Do not provide private material. Daily unattended operation requires separate production state and scheduler, provenance maintenance integration and a real successful evidence cycle.

This document intentionally does not provision GitHub environments or implement a remote writer. Do not run key generation merely because a rehearsal passed.
