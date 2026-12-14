# Ondes — coordination atomique par origine (lot 5b)

Périmètre : cinq moteurs autonomes, Grosses Ondes Concerts/Festivals/Radios et P'tites Ondes Sorties/Lieux permanents. Le catalogue radio de P'tites Ondes n'est pas un moteur autonome identifié.

Le module `automation/common/ondes_origin_cadence.py` propose un contrat de réservation par origine exacte (schéma, hostname, port effectif), indépendant des données éditoriales et des règles robots. Il n'effectue aucune requête réseau. Il ne rend aucune annonce admissible ou inadmissible à la publication.

Le stockage SQLite fourni est une référence locale de transaction atomique pour les tests, pas un stockage partagé entre runners GitHub. Les transactions sont courtes et ne couvrent jamais l'attente ou le téléchargement. Les origines distinctes peuvent avoir simultanément des réservations actives. Un conflit sur la même origine produit une échéance de reprise. Le délai conservé tient compte de la dernière requête achevée et de la contrainte de cadence du nouveau demandeur. La fin de lecture de robots peut transmettre l'intervalle nouvellement découvert. Un ancien détenteur ne peut pas libérer la réservation d'un autre.

## Conditions impératives avant raccordement réel

- Choisir un stockage partagé privé doté de transactions atomiques et d'une horloge de référence commune ; aucune nouvelle infrastructure, permission ni secret n'est créé dans ce lot.
- Prévoir un délai absolu et **effectivement interruptible** pour l'ensemble du transport (DNS, connexion, lecture, redirections, reprises). Un timeout par opération socket ne suffit pas. Ne jamais commencer une requête qui ne peut plus finir avant l'échéance de sa réservation.
- Une réservation expirée ne peut être récupérée en sécurité que si l'ancien transport est garanti arrêté à son échéance. Le modèle de récupération testé suppose cette garantie. Les transports actuels n'ont pas encore été raccordés à cette obligation.
- Ne pas transformer une réservation en autorisation robots : les règles restent évaluées par agent et chemin ; TLS, DNS, plafonds, et autorisations contractuelles restent indépendants.
- En cas d'erreur de stockage ou de résultat transactionnel ambigu, ne pas effectuer de requête prétendument coordonnée. Prévoir un report et son diagnostic, sans perdre les candidats ; pas de mécanisme de contournement silencieux.
- Définir la rétention/compaction de l'état et un budget raisonnable, ainsi que l'observation des reports et des gains réels de couverture avant activation.
- Tester le backend partagé avec deux runners, et vérifier les différences de temps, interruptions et conflits. Ne pas utiliser un groupe de concurrence unique pour les cinq moteurs.

Aucun workflow n'importe le coordinateur dans ce lot. Les tests locaux ne prouvent pas la coordination distribuée effective.
