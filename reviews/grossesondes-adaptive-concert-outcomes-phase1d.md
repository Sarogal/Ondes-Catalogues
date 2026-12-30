# Issue #349 — phase 1d : résultat Concerts observé, sans attribution abusive

Diagnostic autonome hors ligne (sans modification de la production), à partir
des cinq entrées existantes : registre intake, rapport official_recheck,
approbations privées **persistées**, catalogue avant et catalogue après.
Un sixième instantané de déploiement est facultatif. Les instantanés doivent
être capturés par un appelant de confiance et conservés dans l'ordre réel,
y compris pour deux mises à jour le même jour. Le champ updatedAt est une
borne journalière, pas une preuve d'heure ni d'authenticité.

La jointure exige une relation unique candidat/événement dans le rapport,
un candidat non révoqué en quarantaine, une approbation persistée avec preuve
et la même URL/date exacte, puis une identité publique strictement identique
et la trace d'ajout du Publisher. Une présence préalable par ID, URL/date
ou collision artiste/salle/jour est écartée. Une collision publique ou
un changement de programmation rend l'appariement indéterminé, non négatif.
Aucun nom, URL ou ID privé n'est imprimé ; seuls des agrégats sont retournés.

Le diagnostic distingue proposition non persistée, approbation non observée,
delta observé du catalogue et présence dans l'instantané de déploiement fourni.
Ce dernier n'est pas une preuve que l'URL Pages a été interrogée. Le delta
n'est pas non plus une preuve de causalité. Aucun genre inventé, aucune
approbation créée, aucune modification du catalogue ni des protections.
Les corrections d'événements existants ne sont pas encore mesurées.

Exécution facultative sur les fichiers locaux privés, sans réseau :
`python -m automation.concerts.adaptive_outcomes --registry REGISTRY --review REVIEW --approvals APPROVALS --baseline BEFORE --current AFTER [--deployed PAGES]`.
Ne pas utiliser les propositions temporaires du recheck comme approbations
persistées. Ne pas additionner plusieurs rapports qui se recouvrent.

Pas de score source : le lien stable tentative/source/candidat, les reçus
et le journal idempotent doivent encore être raccordés aux cycles naturels.
Les observations ne modifient ni les rotations ni les budgets. Le lot est
indépendant du transport ; la CI est obligatoire avant toute fusion.
