# Issue #349 — phase 1e : origine des candidats Concerts

L'observation est capturée à chacun des 44 points d'enregistrement déjà
existants dans scan_venues, y compris les détails RSS différés. Ne change
ni la fiche retenue par le dédoublonnage actuel, ni l'ordre de collecte,
ni les budgets, ni la qualification. Aucun appel réseau supplémentaire.

Le rapport privé discovery lie candidat, ID stable du registre sources,
empreinte SHA-256 des champs d'identité brute, heure du lot et créneau.
Un passage root avec dispatch observé et sans erreur de source est exigé.
Plusieurs origines, une identité divergente, une collision avec un canal
tiers/API ou une télémétrie absente rendent l'origine inconnue. Une
observation répétée identique au sein d'une même source reste unique.
L'empreinte exclut les annotations produites par triage ; elle n'est
ni une preuve d'identité musicale ni un reçu de publication.

Le registre intake contrôle à nouveau le lien exact avant persistance.
Il garde firstDiscoveryOrigin uniquement à la création du candidat,
jamais de rétro-attribution aux entrées historiques. latestDiscoveryOrigin
désigne le lot courant du candidat, absent si le rattachement est ambigu
ou non mesuré. Les anciens états restent dans l'historique Git ; aucune
décision existante, signature de stabilité ou protection n'est modifiée.
Les autres routes qui n'embarquent pas ces métadonnées conservent leur
fonctionnement. Les données restent dans les fichiers privés existants,
sans diffusion dans les journaux publics.

Cette phase instrumente les agendas de salles/organisateurs déjà inscrits
au registre ; les API, calendriers tiers et Festivals ne reçoivent pas de
crédit. Les reçus ne sont pas encore reliés à une preuve d'approbation
immuable, à un résultat de publication ni à un score. La persistance des
reçus à travers toutes les étapes réelles reste à contrôler après une
collecte naturelle, sans produire de récompenses rétroactives.

Tests hors ligne : 12 nouveaux cas, 25 tests au total avec transport et
socle shadow, sans réseau. Les scénarios couvrent ambiguïtés, absence de
transport, conservation des refus, réapparition historique, changement
d'identité, itinéraire et attribution RSS différée.
La CI complète est obligatoire. Cette PR dépend de #1773 ; ne pas fusionner
pendant la fenêtre de contrôle de #1739/#1740 ni déclencher de collecte.
