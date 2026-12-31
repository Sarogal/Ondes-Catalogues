# Issue #349 — phase 1g : rapprochement privé source / résultat catalogue

Ce lot relie les reçus de proposition de la phase 1f aux résultats constatés
par le diagnostic 1d. La jointure est effectuée uniquement après les
contrôles existants de nouveauté, identité, unicité, approbation persistée
et trace d'ajout dans les instantanés du catalogue. Un instantané de
déploiement fourni peut confirmer l'observation distinctement, sans
prétendre qu'une lecture réseau Pages ou un reçu Publisher a eu lieu.

Entrées : instantané intake effectivement utilisé pendant la relecture,
instantané intake courant, rapport de relecture, registre d'approbations
effectivement persisté, catalogues avant/après, registre effectif des
sources et éventuellement instantané de déploiement. L'appelant doit
authentifier et conserver ces instantanés dans l'ordre réel. Le reçu
est recalculé exactement, y compris l'empreinte de l'approbation.
La source doit rester unique dans le registre ; une identité modifiée,
un candidat révoqué ou une provenance devenue ambiguë bloque l'attribution,
pas le fonctionnement du moteur.

Le résultat privé contient une ligne par ID d'événement concordant, avec
la provenance de l'observation initiale et le créneau, ainsi que des
comptages séparés des deltas et des observations de déploiement.
Le diagnostic agrégé 1d reste inchangé pour son CLI ; l'adaptateur est une
fonction Python sans CLI ni accès réseau. Ne pas journaliser les lignes
d'évidence, ni additionner des rapports recouvrants. Ne jamais utiliser un
rapport temporaire de propositions à la place du registre persisté.

Aucune modification de la qualification, du Publisher, du budget ou de la
sélection. Les compteurs de sources sont des preuves de rapprochement à
partir d'instantanés fournis, non une causalité et non des récompenses.
Le journal idempotent, la jointure aux coûts de la tentative d'origine,
les reçus de déploiement authentifiés et l'intégration aux cycles
naturels restent à réaliser et vérifier. Les corrections de fiches
existantes et les résultats Festivals ne sont pas encore attribués.

13 nouveaux tests hors ligne ; 64 tests adaptatifs locaux réussis
(y compris les phases précédentes). Aucun test sur un cycle en production
n'est revendiqué. PR empilée sur #1775, sans fusion avant la fin de la
fenêtre de contrôle ni CI complète sur la base définitive.
