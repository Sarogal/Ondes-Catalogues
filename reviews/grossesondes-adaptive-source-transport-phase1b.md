# Issue #349 — phase 1b : télémétrie transport des agendas Concerts

Instrumenter uniquement la lecture existante des agendas de salles/organisateurs
dans `discover.scan_venues`, y compris robots.txt, redirections, flux et
détails RSS différés. Ne change ni la rotation P1/P2, ni la sélection des
liens, ni les plafonds ni les règles robots/cadence. Un cache robots partagé
n'attribue sa lecture qu'à la source qui l'a initiée.

Une tentative de transport est une préparation urllib HTTP(S) après la
vérification de cadence, y compris les redirections permises ; elle n'est
ni une réponse réussie ni un nombre de paquets TCP. Les appels logiques, les
appels échoués et le temps de lecture (incluant les attentes existantes) restent
distincts. Les catégories fermées sont root/robots/auxiliary/feed/rss_detail ;
aucune URL ou exception brute n'est copiée dans cette télémétrie. Les
autres canaux (tournées, API, Festivals) ne sont pas instrumentés par ce lot.

La télémétrie est conservée dans `daily-metrics.json` par l'écrivain privé
existant. L'adaptateur shadow joint la source par ID et nom de registre ;
l'heure de l'observation est celle du rapport discovery et non celle de
reconstruction des métriques. Les champs absents/invalides restent inconnus.
Les données sont diagnostiques : aucune attribution de résultat vérifié ou
publication, aucun gain revendiqué. La mémoire shadow n'est pas encore
alimentée automatiquement en production. Le classement n'est pas activé.

Tests hors ligne : vrai traitement urllib des redirections via transport
de substitution, erreur HTTP 503, absence d'appel supplémentaire, cache
robots utilisé par deux sources, refus robots, persistance des compteurs,
ID homonyme, rejeu d'un rapport reconstruit, compteur invalide. Les 10 tests
du socle restent applicables.

**Précaution de déploiement** : discover.py et intake_metrics.py appartiennent
aux chemins de déclenchement automatique de l'intake Concerts après fusion.
Ne pas fusionner pendant la fenêtre d'observation des précédents correctifs ;
ne pas déclencher manuellement de cycle. Avant activation de la mesure,
confirmer la fin de la fenêtre et la CI complète. Les étapes suivantes sont
l'instrumentation Festivals, le raccordement des preuves/reçus Publisher et la
persistance du journal shadow dans l'écrivain existant.
