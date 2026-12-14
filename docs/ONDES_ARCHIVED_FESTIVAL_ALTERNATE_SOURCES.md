# Surveillance des éditions archivées : annonces officielles alternatives

## Constat du 14 décembre 2026

Deux éditions archivées en 2026 disposent d'une annonce 2027 sur une autre source primaire :
- Superbowl of Hardcore : l'ancien site organisateur affiche toujours 2026 ; la salle Jardin Moderne annonce la nouvelle édition.
- We Metal Fest : l'URL historique est une fiche OpenAgenda de 2026 ; la billetterie officielle du Plan présente la nouvelle édition.

## Premier raccordement

Le registre `ARCHIVED_ALTERNATE_SOURCES` contient des routes de lecture exactes, revues avec l'identité de l'archive et le titre actuel. Il ne contient pas les dates de l'événement. Les archives signées sont inchangées. Une route non reconnue ne peut ni modifier un parent ni nominer un hôte.

Les routes alternatives consomment les créneaux prioritaires de la rotation archivées existante (trois sur dix au maximum, après les reprises existantes). L'intake lit la page via le transport HTTPS à DNS épinglé, puis applique la preuve de dates visibles. Une plage explicite peut contenir des jours individuels inclus dans cette plage ; plusieurs plages incompatibles ou de simples jours isolés ne deviennent pas un festival continu. Le lecteur commun accepte les expressions du jour-mois au jour-mois-année avec jours de semaine facultatifs.

Pour une page de salle ou de billetterie expressément revue, une observation complète suffit à former une proposition privée, sans imposer une deuxième journée. Le Publisher doit télécharger à nouveau l'URL exacte autorisée et appliquer le validateur indépendant avec l'identité de l'archive signée. Aucun contenu de page, URL arbitraire ou champ de publication issu du patch n'est une preuve. Les autres voies conservent leurs règles. Aucune reprise de coordonnées, de lieu, de tarif, de programmation ou d'horaires 2026. La proposition de dates ne crée pas de point cartographique.

## Limites et suite

Ce lot raccorde les deux routes contrôlées et fournit un modèle réutilisable ; il ne découvre pas encore automatiquement les nouvelles URL de salles/billetteries pour toutes les archives. Prochain raccordement : agendas des salles, liens professionnels vérifiés et alias, avec sélection bornée et preuve de provenance répétée par le Publisher. Les fixtures de tests sont synthétiques, représentatives des formats visibles ; la collecte réelle et la publication n'ont pas encore été observées. Les enrichissements actuels de ville, coordonnées et programmation restent à contrôler pour les nouvelles fiches. Le transport des routes alternatives réutilise le lecteur HTTPS épinglé ; le chantier de cadence robots multi-processus n'est pas terminé.
