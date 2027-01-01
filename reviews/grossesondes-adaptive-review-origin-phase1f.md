# Issue #349 — phase 1f : lien privé entre observation et proposition

L'étape official_recheck conserve, dans son rapport de propositions
privé existant et uniquement si le rapprochement est non ambigu, un reçu
sourceProposition (champ sourceProposalReceipt). L'identité brute réellement
relue, l'ID d'événement, les dates/créneaux des observations et l'empreinte
canonique de l'approbation proposée sont rattachés au même identifiant stable
de source. L'origine initiale et la dernière observation doivent correspondre
à l'identité relue et à la même source ; chronologie vérifiée. Aucune
rétro-attribution aux candidats historiques.

Le nouveau module fournit un rapprochement exact avec un registre
d'approbations persisté fourni par un appelant de confiance. Une approbation
absente, modifiée, révoquée ou dupliquée ne correspond pas. Les empreintes
ne sont pas des signatures cryptographiques d'authenticité. Le reçu
n'est ni une validation musicale supplémentaire, ni une approbation
persistée, ni une preuve de proposition publiée. Le rapport temporaire
de propositions ne doit jamais être utilisé comme registre effectivement
persisté, même si les objets se correspondent.

Aucun changement des approbations elles-mêmes, de la logique de vérification,
de l'autorité éditoriale, du budget ou de la rotation. Une provenance inconnue
n'empêche pas une approbation normale. Les reçus ne sont pas imprimés
dans le journal d'exécution. Ils ne donnent pas encore de récompense
aux sources ; le rapprochement au résultat Publisher et le journal
privé idempotent doivent encore être raccordés aux cycles naturels.
La conservation effective des rapports/reçus dans les états privés
de production reste à démontrer après déploiement.

Tests locaux hors ligne : 12 nouveaux cas, notamment le chemin
official_recheck.process et le maintien de la proposition si la provenance
manque. Les tests injectent un vérificateur de fixture ; ils ne constituent
pas une preuve de publication réelle. Pas de modification publique, ni cycle
forcé. Lot dépendant de #1774 ; ne pas fusionner avant validation CI de
la pile finale et clôture de la fenêtre d'observation.
