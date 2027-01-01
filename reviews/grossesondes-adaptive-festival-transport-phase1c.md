# Issue #349 — phase 1c : observation du transport régional Festivals

Lot dépendant de la PR #1771 (socle transport partagé), sans activation de la
sélection adaptative. Le balayage régional conserve son budget de 8 lectures
et sa rotation actuelle, y compris les pages de pagination déjà admissibles.

- Le lecteur institutionnel `official_watch.get_page` comptabilise uniquement
  les tentatives de dispatch urllib et les redirections permises.
- Le lecteur `dns_pinned_https.fetch_public_html` comptabilise les appels à
  son transport vérifié. Aucune modification DNS/IP/TLS, de l'autorisation
  d'URL, du plafond de redirections ou du contrôle de réponse.
- Le scope de mesure est ouvert uniquement autour de la lecture régionale
  choisie par le moteur existant, pour une racine ou une page déjà autorisée.
  L'injection d'un lecteur de fixture ne produit pas de coût fictif.
- Capture des appels logiques, tentatives de transport, appels échoués et
  durée. Le compteur est un indicateur de dispatch, pas une mesure de paquets
  ni une promesse de réponse réussie. Erreurs HTML après lecture restent
  diagnostiquées séparément.
- Les diagnostics privés existants conservent les coûts validés et leur
  date/heure, sans créer de nouvel état d'autorité ni d'URL de collecte.
  Toute valeur hors contrat, date incohérente ou méthode inconnue est omise.
  Ne pas remplacer un ancien coût inconnu par zéro.
- Le parseur shadow intègre les coûts des racines présentes au registre
  fourni, avec la même identité quotidienne pour éviter le double comptage.
  Les coûts de pagination restent séparés dans les diagnostics ; ils ne
  produisent pas de nouvelles racines de sélection. Les racines partagées
  dérivées du registre Concerts devront être ajoutées au registre effectif
  fourni à l'adaptateur par son futur intégrateur. Aucune récompense pour
  les liens découverts non qualifiés.

Validation hors ligne : 6 nouveaux tests transport et diagnostics ; 10 tests
socle ; 63 tests régionaux existants. La CI complète vérifiera aussi les
contrats Publisher et la parité Concerts héritée. Le checkout local est
partiel : une campagne complémentaire official_watch a 23 succès et une
erreur d'import d'une dépendance Publisher absente du checkout (non évaluée).

**Déploiement différé** : les chemins Festivals surveillés déclenchent
l'intake après fusion, donc laisser la PR ouverte jusqu'à la fin de la
fenêtre de contrôle des PR #1739/#1740 et validation de la CI. Retargeter
vers main après la fusion de #1771 ; revoir la CI sur la base finale.
Le raccordement des preuves, reçus Publisher, journal privé et l'activation
restent à livrer.
