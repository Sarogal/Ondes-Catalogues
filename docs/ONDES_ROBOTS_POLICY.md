# Ondes — politique commune d'exploration (lot 1)

## Contrat
- Les règles d'accès technique sont distinctes de la qualification de l'événement et de la publication.
- Le domaine concurrent `sueurdemetal.com` et ses sous-domaines sont exclus indépendamment de robots.txt.
- Le module hors réseau `automation/common/ondes_robots_policy.py` produit des décisions liées à l'origine exacte, réévaluées par chemin et agent.
- HTTP 404, HTTP 200 vide/commentaires seuls, déclaration sitemap seule ou aucune règle applicable : exploration possible sous réserve des autres protections.
- 401/403/429, redirections, 5xx, erreurs de transport, documents non reconnus et exclusions applicables : retenus.
- Les directives de cadence applicables nécessitent un mécanisme de planification adapté. Ne pas transformer cette retenue temporaire en exclusion définitive du domaine.
- Les transports, identités d'agent historiques, budgets et règles éditoriales existants restent inchangés.

## Exigence de non-régression fonctionnelle
Ce chantier doit augmenter la couverture, pas ajouter une étape de validation. Toute annonce qui satisfait les critères actuels du Publisher doit rester publiable automatiquement. Aucun nouveau quorum de sources, aucune validation humaine supplémentaire, aucune obligation de recouper une donnée officielle déjà suffisante. Les recherches indépendantes sont destinées aux champs encore non prouvés, pas à requalifier systématiquement les fiches déjà valides. Une commune administrative suffisamment prouvée doit rester cartographiable sans exiger une adresse précise du site. Mesurer les gains ET les pertes, les refus et les nouvelles publications ; corriger toute régression avant déploiement.

## Déploiement progressif
1. Socle commun et adaptation du lecteur de rapprochement artiste/festival (cette PR).
2. Concerts : inventorier les appelants de discover.robots_allow, source_evidence_probe.safe_fetch et les adaptateurs spécialisés ; conserver DNS/TLS et caches.
3. Festivals : examiner le transport générique et les collecteurs spécialisés ; éviter les vérifications redondantes.
4. Radios, Sorties et Lieux permanents : identifier les transports réels, interfaces API et sources avec règles contractuelles distinctes ; ne pas appliquer aveuglément une politique de crawling aux exports autorisés.
5. Mesurer les refus, absences, sources accessibles, délais et gains de couverture. Prévoir un cache borné par origine et date d'expiration. Respecter les délais de collecte sans perdre les candidats ; prévoir une reprise planifiée.

Ce premier lot n'installe pas encore de cache réseau partagé ni de filtre global à tous les transports. Aucun changement de catalogue ni du Publisher.


## Coordination des transports (état après lots 4a–4c et préparation lot 5)

Le sondage privé Concerts dispose d'une file de reprise par candidat et d'un cache de robots à cadence positive (24 h maximum). Son workflow est sérialisé par le groupe `grossesondes-concerts-public-private-intake`. Cela ne couvre ni les autres processus du même cycle ni les runners indépendants. Les cache GitHub Actions et les artefacts ne constituent pas un verrou distribué.

Le transport historique `discover.download` et le transport générique `dns_pinned_https` rejoignent l'exclusion éditoriale commune avant le réseau (y compris les redirections du premier). Aucun changement des verdicts robots historiques hors domaine exclu ; aucune politique de cadence nouvelle n'est activée par ce lot.

### Contrat de coordination à implémenter

- Unité de coordination : origine exacte (schéma, hostname, port effectif), non URL, candidat, application ou workflow. L'identité de l'agent reste nécessaire pour interpréter les règles ; un état de cadence commun ne vaut jamais permission de chemin.
- Réservation atomique avant toute requête coordonnée, libération après la fin réelle ; échéance calculée à partir du maximum des contraintes applicables et des demandes en cours. Un conflit entraîne un report temporaire, non un refus éditorial. Ne pas dormir en tenant un verrou commun.
- Conserver les protections propres à chaque transport : DNS frais, TLS/SNI, redirections, plafonds, authentification des exports et des API. Toute redirection vers une nouvelle origine doit être contrôlée séparément.
- Ne pas utiliser un groupe de concurrence GitHub unique pour tous les moteurs : cela sérialiserait des domaines sans rapport. Ne pas partager les files éditoriales, HTML d'événements ni secrets entre applications.
- Avant déploiement, vérifier qu'un stockage partagé permet une réservation conditionnelle réellement atomique entre runners, expiration/récupération et tests de concurrence. Aucune nouvelle infrastructure ni permission n'est activée ici.
- Mesurer les reports, les reprises réussies, les pertes de couverture et le débit, sans modifier les contrats de publication. Les lectures avec intervalle proche de la durée du cache nécessitent encore un traitement explicite.

Les autres accès directs (dont les API et les adaptateurs spécialisés) doivent être inventoriés avant d'annoncer une couverture complète. Ce document est un contrat de conception, pas une preuve de coordination distribuée opérationnelle.


## Lot 6a — Concerts historique : comparaison en observation

Le cycle principal de `discover.py` conserve le verdict de `urllib.robotparser` et compare, sur le même document déjà lu et sur chaque chemin consulté, le verdict du lecteur commun. Le cache d'observation est propre au cycle de salles ; pas de deuxième téléchargement, ni d'attente, ni d'écriture dans le registre du coordinateur Git. Les autres appelants de `robots_allow` conservent leur cache habituel.

Le rapport privé de découverte inclut `robotsPolicyObservation` :
- `sameDecision` : accord sur une permission ou retenue sans cadence positive.
- `legacyHeldCommonAllowed` : accès supplémentaire potentiel, non activé.
- `legacyAllowedCommonHeld` : restriction potentielle à examiner avant bascule.
- `legacyAllowedCommonDeferred` / `legacyHeldCommonDeferred` : cadence positive applicable selon le lecteur commun. Il s'agit d'une exigence de cadence, pas d'un report effectivement subi.
- `observationErrors` : comparaison non concluante (notamment URL finale différente ou échec du comparateur).
- `commonOutcomes` : distribution des diagnostics, sans URL, corps robots ou identifiant de candidat.

Ces compteurs portent sur les vérifications de chemins, non sur des domaines uniques ni des concerts gagnés/perdus. Le transport historique peut suivre des redirections : une URL finale différente est classée non comparable ; une URL finale identique ne garantit pas l'absence de redirection intermédiaire. Les réponses 404/403/429/5xx et erreurs réseau conservent leurs décisions historiques. Les exclusions éditoriales préexistantes sont toujours appliquées avant le réseau.

Avant la bascule, analyser les écarts et les sources touchées, préserver les autorisations ordinaires et mettre en place une reprise réelle pour les cadences positives. Aucun changement de qualification, de publication, de budget de lecture ou de fréquence de collecte dans ce lot.

Les différences sont également regroupées par empreinte SHA-256 de la racine historique (128 origines maximum ; compteur de vérifications au-delà du plafond). Cette empreinte permet le rapprochement avec le registre privé, sans recopier les URL. Ce n'est pas une anonymisation.


## Lot 6b — persistance dans le bilan privé existant

Le fichier temporaire `concerts-discovery/candidates.json` n'est pas le bilan durable : le workflow de collecte privée transmet ce fichier à `intake_metrics.py`, qui écrit `automation/concerts/intake/daily-metrics.json` dans le dépôt privé. Le workflow versionne déjà ce bilan ; aucun nouveau workflow, droit d'écriture ou transfert public n'est requis.

Le champ optionnel `robotsPolicyObservation` est recopié dans le bilan après vérification des compteurs, de leur cohérence, des diagnostics connus et des empreintes d'origine (128 maximum). Les champs inconnus ne sont pas repris ; les corps robots, URL et candidats ne sont pas transférés par ce champ. Trois états distincts : `observed` (y compris zéro vérification mesurée), `not_observed` (ancien rapport sans observation), `invalid_observation` (diagnostic incohérent). L'observation est facultative : elle ne doit pas faire échouer le bilan et encore moins la collecte ou les publications. Les données existantes du bilan ne sont pas modifiées.

Le fichier conserve le dernier cycle réussi, et son historique Git permet de retrouver les cycles effectivement versionnés. Ce n'est pas un historique exhaustif des exécutions échouées ou non persistées. Les résultats réels restent à lire après un cycle de production utilisant les deux lots 6a et 6b. L'observation ne constitue ni une autorisation supplémentaire ni une décision de bascule.


## Lot 7a — Festivals : observation des sitemaps déclarés

Le lecteur `official_programme_sitemap.py` observe la politique commune uniquement dans la voie `robots_first`, qui lit déjà le fichier robots.txt avant de choisir un sitemap déclaré. Les lectures restent au maximum deux dans cette voie. La réponse existante est analysée pour l'agent réel de recherche de sitemap ; les routes de programmation découvertes sont évaluées séparément pour l'agent du transport HTML brut. Le diagnostic ne représente pas une autorisation du navigateur ni une preuve de téléchargement réussi.

Le champ `robotsPolicyObservation` est inclus dans le diagnostic existant de découverte, lui-même conservé dans les `sitemap_checks` du rapport de mise à jour des festivals. Il contient les codes de verdict, les intervalles positifs applicables et le nombre de routes observées, sans copier les corps, URL, jetons ou en-têtes. Une réponse indisponible ne permet pas de déduire un code HTTP (notamment 404). Le lecteur de sitemap actuel garde ses décisions et ses budgets, y compris si le comparateur échoue. La voie sitemap racine sans lecture robots, le navigateur, les appels d'API et les autres transports Festivals ne sont pas encore raccordés.

Aucune modification de la qualification, de la publication ou de la rotation des festivals. Avant une éventuelle bascule, vérifier les écarts réels et traiter les cadences sans perdre la reprise des sources. La persistance effective des diagnostics en production reste à constater.


## Lot 7b — exclusion commune du transport Festivals historique

Le transport `official_watch.py` utilise désormais l'exclusion éditoriale commune avant admission dans l'inventaire de sources et avant création de requêtes HTML/JSON. Les redirections conservent leur garde historique de même domaine et la même exclusion. Le lecteur `official_programme_sitemap.py` applique également l'exclusion avant lecture du fichier robots ou du sitemap et avant appel de son lecteur injectable. Les domaines officiels ordinaires, leurs budgets et leurs conditions de publication restent inchangés.

Le workflow privé Festivals récupère le dépôt public complet dans `application/` : le module commun se trouve donc à côté de `festival-automation/`, sans nouvelle configuration ni secret. Les rapports de synchronisation Festivals contenant les diagnostics du lot 7a sont déjà archivés dans l'artefact `grossesondes-synchronisation-candidat` pendant 14 jours ; il ne s'agit pas d'un registre durable privé. Aucun diagnostic nouveau n'y contient de corps robots ou de jeton. L'observation effective des cycles récents reste à vérifier.

Ce lot ne remplace pas encore le lecteur historique par une session de cadence et ne prétend pas couvrir tous les transports ou le navigateur. Les règles d'autorisation de publication ne changent pas.


## Lot 7c — préparation de la cadence des sitemaps déclarés

Le paramètre explicite `enforce_declared_policy=True` permet d'évaluer puis d'appliquer la politique du document robots déjà lu dans la voie `robots_first`. Par défaut il est désactivé ; aucun appelant de production n'est modifié. La rotation des sitemaps déclarés est conservée parmi les chemins autorisés, en privilégiant le délai applicable le plus court. Un chemin alternatif doit être explicitement déclaré sur la même origine ; aucune URL n'est inventée et aucun téléchargement de plus n'est réalisé.

Le budget de cette voie reste deux lectures maximum. Une cadence courte utilise `PacedPolicy`, avec son budget total d'attente de 10 secondes. Le compteur commence après le retour de la lecture de robots.txt. Si l'attente dépasse le budget, le rapport expose `DECLARED_SITEMAP_CADENCE_DEFERRED` et un `retryAfterSeconds` numérique, sans lancer la lecture XML. Un refus de politique utilise un code distinct `DECLARED_SITEMAP_POLICY_HELD`, sans fausse échéance de reprise. Les diagnostics ne contiennent pas le corps robots ou les URL des sitemaps.

Limites : le délai de reprise est un diagnostic, pas encore une réservation persistante ; il serait insuffisant de relire robots.txt à chaque cycle pour les intervalles supérieurs à 10 secondes. Avant activation, il faut conserver une reprise bornée, rattacher l'identité de la source à la rotation existante, revalider la politique et éviter de contourner un report par une autre voie de collecte. Les pages HTML ultérieures, le navigateur, les sitemaps racine et les autres transports ne sont pas couverts par ce paramètre. Aucune règle d'admission ou de publication n'est modifiée.


## Lot 7d — reprise sérialisable d'un sitemap déclaré

Le checkpoint privé `DeclaredSitemapRetry` mémorise uniquement une lecture différée : document robots borné à 32 Kio, identité de l'origine, empreinte du sitemap explicitement déclaré et heure de fin de la lecture robots. À la restauration, il vérifie l'origine, les bornes, la fraîcheur (24 h maximum), retrouve exactement le sitemap parmi les déclarations, reparcourt la politique et recalcule l'attente. Il ne réutilise ni IP ni autorisation de transport ; le lecteur HTTPS conserve ses propres vérifications DNS et TLS.

Un passage prématuré conserve le checkpoint sans nouvelle lecture réseau lorsque le budget d'attente ne suffit pas. Après l'échéance, le sitemap exact est repris même si le tick de rotation a changé. Un checkpoint invalide ou expiré est abandonné et la lecture robots ordinaire redevient nécessaire. Après tentative de lecture XML, le checkpoint est consommé ; les erreurs de lecture restent du ressort de la rotation ordinaire.

Le checkpoint contient le corps robots : il ne doit jamais être ajouté aux diagnostics publics, aux artefacts de synchronisation publics ou aux logs. L'interface d'export est sérialisable, mais le stockage privé effectif, la sélection équitable des reprises et l'intégration des autres voies d'accès restent à faire. Le calcul inter-cycle utilise une horloge murale injectée, pas une horloge distribuée. Les intervalles atteignant la durée de fraîcheur peuvent encore être différés sans progrès ; une stratégie spécifique est nécessaire avant activation. Aucune mise en production ni changement de publication dans ce lot.


## Lot 7e — sélection équitable des reprises déclarées

Le module `declared_sitemap_retry_queue.py` prépare une rotation bornée de deux créneaux au maximum. Il accepte uniquement les origines fournies par le registre signé et indépendamment éligibles ; un checkpoint ne peut pas ajouter une origine. Les reprises échues sont ordonnées par échéance, puis par clé d'origine ; les reprises prématurées ne consomment aucun créneau. Si une recherche ordinaire et une reprise sont disponibles, chacune bénéficie d'un créneau lorsque le budget vaut deux. Avec un seul créneau, le tick fourni alterne les deux voies (le futur appelant doit faire avancer ce tick à chaque cycle éligible).

Le registre sérialisable privé est borné à 64 origines. Les enregistrements invalides, expirés, retirés du registre signé ou dupliqués sont écartés. Un intervalle égal à la durée maximale de fraîcheur n'offre aucune fenêtre de reprise valide : il n'entre pas dans cette file et l'origine reste dans la rotation ordinaire. Le compteur de dépassement de capacité est explicite. Le résumé ne contient que des compteurs ; le corps robots reste exclusivement dans l'export privé.

Le Publisher cloud actuel ne dispose que d'un accès de lecture à l'intake privé. Ce lot n'ajoute pas de secret ni de permission d'écriture. La file n'est pas encore connectée au workflow : il faut une voie privée d'écriture et un ordonnancement commun avec les lectures HTML, navigateur et sitemaps racine pour ne pas contredire le délai. Un appelant ne doit pas interpréter la sélection comme une autorisation de collecte, ni utiliser la rotation ordinaire pour contourner une cadence. Les reprises ne sont pas un mécanisme de publication et le mode de production reste inchangé.


## Lots 9a et 10a — exclusion commune des sources web P'tites Ondes

Les liens issus des pages municipales passent par `ptitesondes_dynamic_municipal_source_links._safe_url`. L'exclusion commune est appliquée après résolution des liens relatifs, avant nomination d'une URL. Le transport des sources inconnues `ptitesondes_unlisted_source_safe_recheck` réutilise cette garde avant DNS et avant chaque lecture de redirection autorisée. Le lecteur municipal applique également cette exclusion avant son lecteur injectable et la consultation du cache. Le préflight des lieux permanents l'applique via `safe_host`, avant requête HTML ou autre preuve issue d'une URL.

Les domaines ordinaires, leurs liens relatifs et leurs paramètres déjà admis conservent leurs règles. Les APIs OpenAgenda, DILA, Opendatasoft, IGN et les exports autorisés ne reçoivent pas de nouvelle requête robots.txt. Les vérifications d'identité, de coordonnées, de sources et les critères de publication restent inchangés.

Ce premier raccordement porte sur l'exclusion éditoriale ; les cadences robots.txt et les autres transports des deux moteurs restent à examiner. Aucun workflow, secret, accès externe ou changement de catalogue public n'est ajouté.


## Lot 6c — durée des cadences observées en production Concerts

Premier bilan privé réellement observé le 14/12/2026 à 10:30 UTC : 460 vérifications, 357 accords, 98 vérifications avec cadence positive sur 10 origines, 4 nouvelles retenues potentielles (`ROBOTS_INVALID`, une origine), 1 observation indisponible. Ce sont des vérifications de chemins, pas des téléchargements ou des concerts perdus.

Le diagnostic supplémentaire conserve le nombre de vérifications avec cadence par tranche de secondes (1–3, 4–10, 11–60, 61–86400), ainsi que le maximum observé pour chaque empreinte d'origine déjà retenue par le diagnostic borné. Aucun corps robots, URL ou appel réseau supplémentaire. Les compteurs par tranche incluent les vérifications au-delà du plafond de regroupement par origine. Le bilan privé vérifie les bornes, la couverture des empreintes et le total des tranches. Une observation ancienne ou invalide sur ce champ facultatif n'invalide pas le reste du bilan.

Ces mesures serviront à sélectionner les origines éligibles à une gestion locale des délais courts et à dimensionner les reprises longues ; elles ne mesurent pas la durée réelle du cycle et n'activent pas une cadence. Les refus potentiels pour documents invalides doivent être diagnostiqués séparément. Aucun changement de collecte ou de publication.


## Lot 6d — pilote de cadence courte du collecteur Concerts historique

Le paramètre facultatif `discover.py --short-cadence-origin https://exemple.fr` raccorde le transport de `scan_venues` (agenda, fiches, flux et probes RSS de cette voie) à une cadence locale pour une seule origine HTTPS explicitement choisie. Le pilote ne s'active que sur une décision positive du lecteur commun de 1 à 3 secondes et une permission historique positive. Les refus historiques, délais longs, documents non comparables et autres origines conservent le comportement antérieur. Aucune réécriture du registre ni nouvelle requête robots. Le CLI et le workflow de production restent désactivés par défaut.

Le temps monotone est relevé après la lecture robots et après chaque téléchargement de l'origine. Un handler urllib intervient avant chaque requête, y compris les redirections suivies par urllib ; aucune nouvelle autorisation de redirection ou d'accès n'est créée. Le budget de pages existant est conservé : six lectures à trois secondes peuvent nécessiter dix-huit secondes cumulées, sans supprimer les dernières fiches. Le temps total du cycle augmente avec les lectures réellement effectuées. Si une attente ne s'achève pas, le transport lève un diagnostic distinct avant d'émettre la requête ; la rotation générique ne comptabilise pas cette fiche comme tentée dans ce cas. Les autres échecs et refus conservent leur rotation historique.

Le pilote expose un résumé de l'intervalle actif et des attentes dans le rapport temporaire de découverte. Il n'est pas encore persisté dans le bilan quotidien. Les tests simulent les horloges et les appels du handler, sans accès réseau. Avant activation : sélectionner une origine d'après les mesures réelles, vérifier le budget de temps du workflow et les autres transports concurrents, puis observer une campagne de production. Il ne couvre ni les requêtes d'autres processus, ni les collecteurs partenaires/API, ni les cadences supérieures à trois secondes. Ce n'est pas une garantie de coordination globale, et aucune règle éditoriale ou de publication n'est changée.


## Lot 6e — raccordement manuel du pilote Concerts

Le workflow privé Concerts existant expose un booléen `short_cadence_pilot`, désactivé par défaut et utilisable seulement sur un déclenchement manuel. Les cycles programmés et post-fusion gardent leur fonctionnement habituel. Aucun nouveau workflow, droit ou secret.

La sélection utilise le bilan privé du dernier cycle (maximum 24 h, 4 Mo), les durées réellement observées et le registre des salles P1. Une seule origine HTTPS connue, avec intervalle de 1 à 3 secondes et diagnostic exclusivement positif de cadence, peut être choisie. Le produit du nombre de vérifications et de l'intervalle est un indicateur approximatif de charge, pas une durée prédite. Si aucune origine n'est éligible, la collecte ordinaire continue. La politique de la source reste relue pendant la collecte. Le pilote reste local à scan_venues.

Le bilan quotidien conserve la durée mesurée de scan_venues, l'empreinte de l'origine sélectionnée, l'intervalle effectivement activé (0 si non activé), le nombre d'attentes et leur durée cumulée, avec des états explicites pour absence de sélection ou de demande. Ces informations ne participent pas aux décisions de publication. Les logs publics ne reçoivent ni corps robots ni URL.

Le budget global du workflow est de 45 minutes. La marge réelle n'est pas encore confirmée ; il faut vérifier un cycle terminé et les mesures de durée avant de déclencher le premier pilote. La coordination avec les autres transports et processus reste à faire. Le changement de workflow ne lance pas en lui-même un pilote et ne modifie aucun catalogue.


## Lot 6f — deuxième origine du pilote Concerts

Premier essai réel du 14/12/2026, run 49297138929 : Hydrophone, intervalle 1 s, cinq attentes, 4,914 s cumulées ; 59 salles lues et 398 pistes contre 59 et 400 au dernier cycle ordinaire. Aucune erreur de salle ou retenue robots dans ces deux rapports. Le scan pilote a duré 695,181 s ; le workflow complet environ 21 min 40 s pour un plafond de 45 min. Une comparaison de deux cycles ne démontre pas à elle seule une absence de régression.

Le paramètre manuel `short_cadence_max_origins` accepte 1 (défaut conservé) ou 2, uniquement avec `short_cadence_pilot=true`. La sélection réutilise le classement de charge et le registre P1 ; déduplique les origines canoniques et retient jusqu'à deux origines mesurées à 1–3 s. Selon le dernier rapport il s'agit d'Hydrophone et de L'Astrolabe. L'intervalle est confirmé pendant la lecture réelle. Si une seule origine est éligible, le comportement et le format du bilan restent identiques. Aucune modification du budget de pages ni des règles éditoriales.

Chaque origine dispose de son horloge de fin de lecture et de ses compteurs indépendants : la lecture d'une autre origine peut contribuer naturellement au temps écoulé, sans imposer une attente globale. Le bilan privé à deux origines expose une liste bornée de deux empreintes et leurs mesures, plus les totaux calculés à partir de ces mesures validées. Les rapports historiques restent lisibles. Les cycles programmés et post-fusion gardent le pilote désactivé ; les délais de 10 s et la coordination inter-processus restent hors périmètre.
