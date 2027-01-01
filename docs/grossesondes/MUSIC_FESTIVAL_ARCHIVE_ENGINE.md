# Moteur international d'archives musicales — lot 1

## Contrat et intégration

Un seul registre extensible, sans restriction de taille ou de notoriété des
festivals : la mémoire nationale `festival-history.json` fournit 173 entrées
de découverte, les 51 entrées internationales du registre
`reviews/grossesondes-music-festival-archive-sources.json` s'y ajoutent.
Ce sont **224 candidats**, non 224 autorisations d'admission ou de collecte.
Les doublons de slug exact sont refusés ; des rapprochements d'alias ou de
festivals homonymes nécessitent encore une revue. Une entrée sans adaptateur ne
cause aucune requête, même si sa fiche historique contient une URL.

Deux sources officielles initiales sont effectivement identifiées et configurées :

- Graspop : https://www.graspop.be/en/history — index de 29 éditions 1996–2026 ;
  les pages /en/history/AAAA contiennent une liste « Played AT GMM in AAAA ».
- Summer Breeze : https://www.summer-breeze.de/en/rueckblick/ — index de 26
  éditions 1997–2025 ; les articles /en/rueckblick/summer-breeze-AAAA-ID/
  contiennent des listes datées par jour. Les autres structures restent held.

L'extracteur ne télécharge ni images, ni vidéos, ni musique ; il conserve les
libellés factuels de programmation, année, URL, date d'observation et empreinte
SHA-256 du document HTML. Les noms de DJ, projets de reprises ou homonymes
peuvent figurer dans ces observations ; ils ne constituent pas une admission.
Un document illisible, incomplet ou inattendu n'est pas assimilé à un festival vide.

La collecte réutilise `source_evidence_probe.safe_fetch` (DNS contrôlé, TLS,
robots.txt, aucun redirect) et des chemins explicitement limités par adaptateur.
Au maximum six pages par passage et une page par origine/jour UTC, ce premier
plafond prudent n'augmente aucun budget de production existant. Avant tout accès
réseau, la réservation est enregistrée dans le checkpoint privé, avec verrou
exclusif par chemin. L'index revient après 30 jours, une liste après 180 jours,
un échec après 14 jours. Un crash ne doit pas annuler la réservation.
Aucune suppression des précédentes observations lors d'une erreur ; nouvelle
version en plus de l'ancienne. Les caps de stockage sont bloquants, pas des
mécanismes de purge automatique.

L'API `review_plan` recoupe les observations avec l'autorité éditoriale
existante et les archives datées. Trois catégories distinctes :
référence déjà admise, corroboration historique candidate, nouveau candidat.
Le rapprochement de nom n'est pas une résolution d'homonymie. La lecture
des références admises ne modifie pas leur accès existant à Concerts.
Tout document généré conserve zéro nouvelle admission et aucune publication.

## Validation et exploitation

Exécution sans réseau et sans écriture (le checkpoint doit être hors du dépôt) :

```sh
python scripts/music_festival_archive_engine.py --state /tmp/go-archive-private.json --as-of 2026-12-30
```

`--review` donne en plus les compteurs de rapprochement contre l'archive
commise à HEAD, sans exposer les observations privées.
`--collect` est une option technique pour un futur pilote approuvé, sur un
runner Linux, sous la date UTC réelle. Elle n'est ni appelée ni planifiée
par cette PR. Le pilote devra utiliser un unique checkpoint privé homologué ;
aucun contournement de budget par multiples chemins de checkpoint.

Tests hors réseau : index multi-festivals, dates, reprise, réservation avant
requête, erreurs, conservation, URL hors périmètre et raccordement à l'autorité
existante. Les fixtures reproduisent les structures textuelles officielles,
pas une validation du transport ni du HTML intégral en production.

## Prochaines étapes

1. Vérifier les deux adaptateurs sur les documents HTML réellement collectés
   par un créneau naturel et un état privé autorisé ; mesurer la persistance.
2. Ajouter Wacken (historique principalement en affiches), Hellfest,
   Motocultor et les autres archives, avec extracteurs JSON-LD/PDF quand
   nécessaires. Préserver les données historiques déjà revues.
3. Étendre automatiquement les candidats depuis le registre national et des
   annuaires spécialisés, valider leurs sources et leur périmètre d'admission.
   Ne pas considérer les annuaires généralistes comme une preuve musicale.
4. Mettre en place une admission durable sécurisée pour les programmations
   officielles spécialisées validées, indépendante du genre/pays manquant.
   Examiner les cas ambigus (homonymes, animations, concerts annulés).
5. Raccorder le collecteur à la planification naturelle et au stockage privé
   sous contrôle des quotas, puis au Publisher existant, sans changer le
   contrat de publication Concerts/Festivals. Étendre à 500 puis 1 000+ festivals.

Aucun cycle forcé, aucune fiche publique modifiée, aucune admission attribuée
au seul fait de figurer dans ce registre. La première PR est un socle de
collecte et de reprise, pas l'automatisation complète de l'admission.


## Evolution du 1er janvier 2027 — archive multi-éditions

Le socle a évolué depuis le lot initial : collecte privée naturelle via
`.github/workflows/music-festival-archive-collection.yml` (03:23 UTC),
réservation durable avant accès réseau, **une seule page par jour UTC au
total**, rotation entre origines, aucun déclenchement manuel du workflow.

- Graspop et Party.San : adaptateurs actifs en lecture privée.
- Alcatraz : https://alcatraz.be/en/history, 19 cartes annuelles constatées
  de 2008 à 2026 dont 18 non vides et 910 libellés bruts (avant dédoublonnage)
  lors de la revue du 1er janvier. L'unique URL officielle est autorisée,
  aucun chemin par année n'est inventé. Activation dans la rotation existante.
- Summer Breeze : non activé pour ce collecteur, sa collecte d'annonces ayant
  déjà un budget protégé sur la même origine.

Le checkpoint multi-éditions conserve les libellés par année sous la même
empreinte du document. Les anciennes observations à année définie par URL
restent compatibles ; aucune migration destructive. Une lecture réussie
n'est pas une validation d'identité ou une admission : les dernières
observations exploitables alimentent la file de qualification existante,
dans le budget de recherche déjà partagé. Les 910 libellés observés lors
de la revue ne sont ni une collecte persistée ni 910 nouveaux artistes.
La validation effective reste soumise au prochain créneau naturel et à la
lecture de la mémoire privée après celui-ci.

### Mesure des résultats

Les compteurs historiques `observedLabels`, `distinctObservedReferences`
et `reviewCounts` restent cumulatifs (versions conservées). En complément,
`currentRosterPages`, `currentRosterEditions`, `currentRosterLabels` et
`currentRosterReferences` ne prennent que la dernière observation non
ambiguë des pages collectées, en excluant les éditions de l'année courante
et les pages held. Une ancienne version reste dans la mémoire, mais ne
gonfle pas ces compteurs. `currentReferenceCounts` partitionne les références
nominales distinctes selon le rapprochement éditorial le plus fort constaté
parmi ces observations. Il ne s'agit pas d'identités résolues, de candidats
effectivement éligibles après le contrôle d'homonymies/du registre privé, ou
d'admissions nouvelles. Seuls des compteurs agrégés sont affichés par le
workflow ; aucun libellé, aucune URL privée, aucun budget supplémentaire.
