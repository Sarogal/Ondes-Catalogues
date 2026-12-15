# Encyclopédie musicale commune — identité, univers, identité visuelle

Lot 1a : index transversal en mémoire, hors réseau. Les sources restent propriétaires de leurs données : encyclopédie privée Concerts, noms observés dans les programmations Festivals, registre international durable. Un rapprochement par nom/alias ne fusionne aucune identité. Aucun changement de Publisher, d'approbation, de cadence ou de catalogue.

Le contrat d’admission existant `scripts/music_common_name_index.py` reste inchangé. Le nouvel index de navigation ne le remplace pas.

Le module `automation/concerts/music_encyclopedia_navigation.py` accepte les trois documents existants (pour l'international : champ admissions du document de planification). Il retourne des références typées, compte les recouvrements et exclut les identités retirées ou archivées. Il ne faut ni publier ni journaliser l'index privé. Les résultats servent à la navigation et à la préparation de vérifications, jamais à prouver un événement.

## Suite fonctionnelle

- Lot 1b : exécuter sur des instantanés privés réels ; mesurer la couverture et les collisions ; raccordement en lecture seule aux deux moteurs.
- Lot 2 : enrichir les identités, genres, univers, sources officielles et identifiants ; garder provenance, confiance et droits par assertion. Les genres de concerts ne deviennent pas des genres individuels de tous les groupes.
- Lot 3 : registre privé de références visuelles, lié aux identités stables et non aux noms seuls. Logo et variantes, URL/source, date, SHA-256, statut de confirmation et conditions de réutilisation. Une image candidate n'est pas une identité validée ; distinguer usage de reconnaissance interne et affichage public. Ne pas télécharger massivement ni publier d'images sans examen des conditions applicables.
- Lot 4 : index visuel et empreintes adaptées aux variations de couleur, contraste, fond et taille ; jeux de tests avec logos proches, sponsors, affiches bruitées et identités homonymes.
- Lot 5 : croiser la reconnaissance visuelle avec l'OCR et les annonces officielles pour proposer la programmation, sans faire d'un score de similarité une preuve automatique.
- Lot 6 : intégrer aux collecteurs et mesurer les artistes supplémentaires correctement identifiés, les faux rapprochements et les concerts/festivals effectivement enrichis.

Aucun logo collecté ni reconnaissance graphique implémentée dans le lot 1a. Les tests utilisent uniquement des exemples synthétiques. Le module n'est pas encore raccordé à la production.
