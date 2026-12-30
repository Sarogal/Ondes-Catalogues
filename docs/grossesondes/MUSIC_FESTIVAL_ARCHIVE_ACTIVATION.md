# Collecte autonome privée des archives spécialisées — activation

Le workflow `music-festival-archive-collection.yml` est exclusivement planifié
à 03:23 UTC, une fois par jour. Il utilise les modes encyclopédiques existants
(`autonomous`, schedule et slot guard activés) et les deux groupes de
concurrence utilisés par les producteurs privés et le Publisher. Il n'expose
pas de déclenchement manuel, ne change pas les variables existantes et ne
déclenche aucune publication.

Le premier adaptateur de production est Graspop. Summer Breeze reste configuré
hors production dans le socle jusqu'à mutualisation de son budget avec la
collecte protégée des annonces Summer Breeze. Ce choix évite deux consommateurs
indépendants pour le même domaine. Plafond : une page HTML par jour UTC, index
compris, avec la politique réseau et robots commune. Aucun appel à Wikidata,
MusicBrainz ou aux services de logos par ce workflow.

## Mémoire et garanties

Le checkpoint dédié, et lui seul, est enregistré dans le dépôt privé
`Sarogal/GrossesOndes` sous
`automation/concerts/intake/music-festival-archive-research.json`.
Le bootstrap initial n'est permis que si le fichier n'a jamais existé sur
main ; une suppression est une erreur et non une remise à zéro.
Chaque réservation est commitée, poussée sans force puis relue sous les
verrous, avant tout accès au site. La collecte est exécutée par un processus
borné (120 s), sans variables d'authentification Git ni données privées en
entrée. Un échec de transport ou de parsing conserve la réservation et la
temporisation, et un conflit Git arrête le passage sans nouvelle tentative.
Une réponse valide ajoute les observations au même checkpoint ; les anciennes
preuves ne sont ni remplacées ni purgées.

Les seuls résultats visibles dans les journaux publics sont des agrégats
(numéros de compteurs, aucune liste privée). Les références nominales sont
distinguées des identités et des admissions. Le rapprochement avec l'autorité
éditoriale engagée dans main est en lecture seule. Ce workflow **ne confère pas
d'admission** ; la future promotion des preuves corroborées doit respecter
les règles d'admission existantes et les homonymies. Les fiches publiques
Concerts/Festivals ne sont jamais modifiées.

Les tests d'intégration utilisent des dépôts Git locaux jetables et des
transports simulés. Ils vérifient la réservation réellement présente dans le
remote avant la requête, la reprise, l'échec, la suppression interdite et
l'absence de requête lorsque la réservation échoue. La première collecte
naturelle doit encore confirmer la disponibilité du transport réel,
l'extraction HTML et la persistance dans le dépôt privé réel.
