# Issue GrossesOndes #349 — phase 1a : observation hors ligne

## Audit de réutilisation (révisions du 30 décembre 2026)

- Ondes-Catalogues `c69b67f8` : Concerts `discover.scan_venues` conserve le
  groupe P1 et limite la rotation P2 ; `intake_archive` conserve observations
  distinctes et décisions, `intake_metrics.describe_venue` agrège lecture,
  détails, erreurs et candidats, `registry_funnel` distingue rapprochements
  exacts publiés, approbations et blocages. Ne pas dupliquer ces autorités.
- Festivals : `official_watch` possède inventaire, rotation persistante, quota
  et priorité aux urgences. `regional_source_diagnostics` conserve un dernier
  état par URL, avec catégories de panne, date et liens thématiques ; ce n'est
  pas un historique exhaustif des requêtes. Les diagnostics de rendement et
  blocker inventory restent distincts des approbations du Publisher.
- GrossesOndes `ab430e54` : Concerts persiste les métriques et le registre
  sous `automation/concerts/intake/` en main privé ; Festivals persiste
  `automation-intake/grossesondes/source-watch-state.json` sur sa branche
  d'intake. Les workflows de collecte ont des groupes de concurrence et des
  protections Git existantes ; ne pas créer un second écrivain de production.
- Modifier ces workflows ou leurs fichiers surveillés déclenche un cycle
  post-fusion. Ce lot n'édite aucun de ces chemins : uniquement nouveau code
  hors ligne, tests et CI PR sans secrets, sans réseau de collecte.

## Contrat shadow

Deux adaptateurs lisent des états existants, sans accès réseau ni mutation de
l'entrée : métriques Concerts et diagnostics d'index régionaux Festivals. La
correspondance Concerts exige un nom de source unique dans le registre ; un
homonyme de salle est omis. Festivals exige l'URL racine et région enregistrées
et ne traite pas la pagination comme une source admise.
Les identités sont des ID de registre, pas des URL dérivées des données.
Les sources ne sont jamais retirées des moteurs ; P1 reste obligatoire.
La couverture Concerts est par département (proxy géographique), Festivals par
région déclarée ; ne pas comparer ces deux dimensions comme une seule mesure.

Le journal v1 conserve les observations pendant 90 jours, triées et rejouables.
Les instantanés régionaux ont au plus une observation par racine/jour ; un
instantané divergent le même jour est signalé, pas compté deux fois. Les coûts
inconnus, les publications et les résultats éditoriaux non attribués restent
null, et ne sont pas interprétés comme zéro. Les pages lues ne sont pas les
requêtes HTTP ; les candidats et liens ne valent pas une nouveauté vérifiée.
La fenêtre récente de classement est de 30 jours. Score lissé
(1 + nouveautés vérifiées + corrections vérifiées) / (10 + requêtes mesurées),
uniquement lorsque toutes les composantes sont connues et indépendamment
attribuées. Le journal est prêt à les recevoir après un raccordement explicite
aux preuves et reçus certifiés ; aucun adaptateur actuel ne remplit ces champs.
La moitié des places optionnelles (arrondie au supérieur) est réservée à
l'exploration, par ancienneté, diversité géographique à égalité et stable ID.
Il s'agit d'une proposition théorique, pas d'un ordre de collecte. Les
temporisations et disponibilités réseau doivent rester celles des moteurs.

Le verrou du fichier frère et le remplacement atomique protègent une exécution
locale concurrente et la reprise ; la persistance distribuée devra utiliser le
writer privé existant, sans force-push. En cas d'échec, l'état précédent reste
intact et les moteurs ne sont jamais bloqués par ce démonstrateur.

## Rejeu observation (données privées, aucun état commité)

Sur les instantanés réels disponibles le 30/12 : Concerts 60 échantillons,
53 P1, 32 P2 au registre, 7 places proposées dont 4 exploration ; Festivals
30 racines, 40 lignes non-racines/non attribuées écartées du rejeu, 8 places
proposées dont 4 exploration. Aucun coût HTTP couplé à un résultat éditorial
attribué par source n'est disponible dans ces instantanés : 0 source mesurée
pour le score de rendement. Aucun gain de couverture ou de publication imputé.
Pas de modification de fiche publique.

## Étapes restant à livrer

1. Instrumenter par tentative et méthode réellement exécutée (requêtes
   incluant échecs et temps, délai de repos, identifiant stable de cycle) puis
   relier les résultats vérifiés et corrections aux preuves indépendantes ;
   relier publication réelle au reçu Publisher exact, sans double attribution.
   Conserver distinctions doublons, rejets et motifs, données périmées.
2. Raccorder le calcul shadow au writer existant, sur cycles naturels seulement,
   mesurer avant/après sans contamination temporelle ; inclure les cas de
   contrôle du registre #348, les sources tournées et les autres routes
   Festivals. Aucun changement de rythme ou de priorité en production.
3. Vérifier la robustesse et l'effet en production sur plusieurs cycles, puis
   proposer une activation bornée, désactivée par défaut, dans une PR séparée.
   Aucune sélection automatique n'est introduite par ce lot.
4. Mutualiser avec Radio et Encyclopédie après validation des contrats et
   des métriques propres à ces moteurs.
