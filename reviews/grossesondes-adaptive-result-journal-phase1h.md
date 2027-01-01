# Issue #349 — phase 1h : journal privé des résultats et coûts Concerts

Le journal accepte uniquement les rapports de métriques privés et les
rapports d'évidence produits par 1g, fournis par un appelant de confiance.
Le créneau réellement utilisé est maintenant conservé dans daily-metrics
(venueScanSlot) par le producteur existant. La jointure exige l'identifiant
stable de source, l'instant d'observation exact (UTC normalisé), le même
créneau et la mesure de transport valide d'un agenda lu avec dispatch
de racine. Les métriques historiques sans créneau restent inconnues ;
pas de rapprochement à la date ou au nom seuls.

Les tentatives mesurées (y compris les échecs) sont retenues 90 jours.
Une même tentative ne compte son coût qu'une fois, même si plusieurs
concerts lui sont associés. Les événements constituent une mémoire
historique d'identités durables, bornée à 200 000 entrées (échec fermé
en cas de capacité maximale, aucune suppression automatique d'identité).
Un événement, candidat ou hash d'approbation ne peut être crédité deux
fois. Des preuves d'un même événement peuvent être rejouées ; une
observation de déploiement peut compléter le constat initial sans
l'additionner. Un conflit de coût ou d'attribution rejette le lot
entier et préserve le checkpoint. Le coût manquant ou expiré reste
inconnu ; le résultat peut être rapproché si la tentative arrive
ultérieurement dans la fenêtre. Un résultat historique ne signifie pas
qu'un événement est encore actif : annulations et révocations sont
gérées par les autorités existantes, aucun score actuel n'est calculé.

Le module expose une fusion pure, un résumé privé et un écrivain local
atomique verrouillé. Aucun CLI, aucun démarrage automatique, aucune
requête réseau, aucun changement de qualification ou de publication.
Le coordinateur de production doit encore authentifier les snapshots,
faire transiter les rapports de preuve et intégrer le checkpoint dans le
commit Git privé protégé. La mémoire n'est pas encore utilisée par le
classement shadow : ni échantillon mature négatif ni correction vérifiée
n'est inventé. Aucun score n'est calculé à partir du seul sous-ensemble
positif des sources. Une présence dans un snapshot de déploiement fourni
n'est pas un reçu d'accès authentifié à Pages.

Tests hors ligne : 17 nouveaux scénarios, 81 tests adaptatifs réussis
localement. Le lot conserve la rotation et les budgets existants. La
persistance réelle devra être démontrée lors d'un cycle naturel,
après CI complète et fin de la fenêtre d'observation. PR empilée sur
#1776 ; aucune fusion prématurée.
