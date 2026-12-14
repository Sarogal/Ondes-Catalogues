# Grosses Ondes — laboratoire public des contrats du catalogue radio

**Branche isolée uniquement :** audit/radio-catalog-contract-ci-20261115.

Ce répertoire héberge uniquement les outils Python génériques de validation de données, les schémas JSON v1 et leurs tests synthétiques. Il sert à exécuter les contrôles sur les runners gratuits du dépôt public, car les Actions du dépôt privé peuvent ne pas démarrer.

**Il ne contient pas** le catalogue radio privé, les flux préparés, les preuves éditoriales, les favoris, des données d'un téléphone, de secrets, ni les sources Flutter privées.

- tests Python sans réseau pour le cache et les logs de logos ;
- contrôles d'identité, d'alias, de stream et de statuts du catalogue central ;
- import reproductible d'un ancien catalogue de secours vers des **candidats non qualifiés** ;
- simulateur de projection des anciens favoris, sans écriture dans l'application ;
- schémas JSON et scénarios synthétiques.

Workflow dédié : .github/workflows/radio-catalog-contract-ci.yml, déclenché uniquement pour les modifications radio-catalog-lab/** de cette branche. Permissions contents: read. **Aucun job de déploiement, aucun transfert Infomaniak et aucune modification de main.**

Résultat constaté le 15/11/2026 : **25 tests unitaires et deux JSON Schema validés** sur GitHub Actions :
https://github.com/Sarogal/Ondes-Catalogues/actions/runs/43700292564

Le projet et le premier import en staging restent exclusivement dans Sarogal/GrossesOndes, branche design/radio-catalog-central-20261114. Toute publication nécessite une validation ultérieure explicite.


## Ondes — lot 8a : transports web radio isolés

La branche de développement `feat/ondes-radio-web-transport-exclusion` part de la révision `e6a2be7412efcf000fb0a2098e551560e17c09dc` du contrôleur radio, sans modifier la révision épinglée d'un scheduler. Elle importe le module commun `automation/common/ondes_robots_policy.py` exactement depuis `main` au commit `ac9cb6b81b8f223950297078329d415fcc155a67` (blob `6060c32324f23d6a87c76e916a8a351e6ca96a73`). La frontière HTTPS des logos, également utilisée par `homepage_url` et les lectures HTML, exclut le domaine concurrent avant DNS. Les validations de port, TLS, taille, redirection et identité existantes ne sont pas relâchées.

La découverte Radio Browser utilise une API et sa propre rotation/reprise. Les flux audio, échantillons de continuité, playlists et HLS conservent leurs contrôles techniques. Ce lot n'ajoute pas de requête robots et n'applique pas encore les délais robots aux lectures web des radios. Il ne couvre pas toutes les autres branches radio ni tous les chemins de récupération des logos. La campagne isolée ne publie rien et ne reçoit aucun secret de publication. Aucun re-pinning, changement de scheduler ou activation automatique.
