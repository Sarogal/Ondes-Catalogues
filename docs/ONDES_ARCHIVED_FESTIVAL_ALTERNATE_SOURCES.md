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


## Deuxième raccordement : agendas officiels et variantes d'identité

La collecte régionale réutilise désormais les alias des archives datées concordantes, ainsi que l'identité exacte obtenue en omettant un suffixe générique « Festival ». Les variantes doivent être non ambiguës : si deux archives revendiquent la même variante, aucune des deux n'est sélectionnée sur ce nom. Une variante historique ne constitue jamais une preuve de l'année suivante. Le titre de l'annonce doit toujours contenir une année future explicite pour le rapprochement historique.

Les agendas officiels https://www.jardinmoderne.org/agenda/ et https://billetterie.leplan.com/en rejoignent la rotation nationale existante (28 à 30 index, 8 lectures au maximum par cycle inchangées). Ce sont des sources de pistes, pas des autorisations de publication. Les pages de détail restent à requalifier par les voies existantes ; les liens externes, les titres proches mais distincts et les années anciennes ne sont pas assimilés à l'archive.

Le registre privé distingue le nombre d'identités historiques reconnues du nombre de variantes de nom. Ce raccordement est générique pour les archives mais les deux premiers index de salles sont explicitement qualifiés. L'extension automatique de la liste des index via les salles et les fournisseurs reste à développer. Les deux éditions 2027 de la PR précédente sont déjà entrées dans le patch privé du 14 décembre après collecte réelle ; leur publication et géolocalisation ne sont pas encore confirmées.


## Troisième raccordement : mutualisation du registre Concerts

Les index Festivals peuvent maintenant être dérivés directement du registre versionné `automation/concerts/sources.json`. Le moteur ne doit pas recopier une liste d'adresses qui divergerait de celle des salles Concerts. Seules les adresses exactes déjà qualifiées comme sources officielles d'agenda, de programmation ou d'accueil actif entrent dans cette voie. Les statuts non vérifiés, les pages d'événement individuel, les URL de billetteries génériques, les requêtes à paramètres, les origines exclues et les départements non reconnus restent hors de cette sélection initiale. La région est obtenue par correspondance du département, sans recherche géographique ni supposition sur la localisation d'une édition.

La rotation régionale existante reçoit les nouvelles sources dédupliquées, sans modifier son budget de huit lectures par cycle. Ce choix élargit la couverture totale, mais peut allonger le délai entre deux passages sur un index ; la fréquence réelle devra être mesurée. Il ne réutilise pas encore le HTML téléchargé par le moteur Concerts : les requêtes restent distinctes. Les index secondaires ciblés conservent leur configuration précédente.

Le registre partagé est dérivé à partir du dépôt de confiance par l'intake et le Publisher. Pour cette voie, la lecture de l'index, la qualification nationale et la relecture institutionnelle indépendante utilisent le lecteur HTTPS à DNS épinglé, sans nouvel hôte issu d'une donnée privée. Le lien et le titre doivent toujours être présents dans l'index relu avant lecture de la fiche. Aucune nouvelle règle de publication, ni coordonnées héritées de la salle Concerts. Le bilan distingue les index mutualisés et les index configurés explicitement. Les tests hors réseau vérifient la dérivation, l'exclusion des liens non admissibles, la transmission à la file existante et le transport. Le registre de 78 salles contient environ 42 routes admissibles supplémentaires selon la simulation de sélection ; le nombre exact est à confirmer en CI et en production.

Les deux éditions 2027 de la PR #1481 sont maintenant présentes sur le catalogue public (144 festivals au dernier contrôle), mais leurs champs ville, salle, GPS et programmation restent à enrichir.


## Quatrième raccordement : commune des éditions publiées

Les deux nouvelles fiches de la PR #1481 sont signées avec dates mais sans coordonnées. Les annonces courantes permettent une relecture supplémentaire : la billetterie officielle du Plan associe explicitement l'édition, la salle, la commune et le département ; l'office de tourisme de Rennes publie pour Superbowl of Hardcore le même intervalle et le bloc Adresse du Jardin Moderne. Le registre de routes revues sélectionne uniquement ces pages exactes, sans données de coordonnées préremplies.

Le Publisher peut désormais inclure une billetterie de salle déjà revue dans sa rotation normale (aucune hausse du budget de sites) et exploiter un bloc adresse d'une annonce complémentaire exactement enregistrée. Les dates, le nom, les affirmations de localisation et les contradictions sont recontrôlés. La commune est résolue auprès du référentiel administratif actuel ; aucune copie de l'adresse ou du GPS 2026. La preuve supplémentaire externe exacte est autorisée dans les sources d'audit uniquement pour la mise à jour géographique de cette édition revue.

Le marqueur produit reste un centre indicatif de commune selon le contrat existant, non le point exact de la salle. Le nom de salle dans la fiche, le point de lieu exact, les artistes et les tarifs de We Metal Fest restent des travaux distincts. Les quatre nouveaux tests utilisent des documents HTML synthétiques représentatifs ; la relecture réelle et la publication du marqueur restent à observer après validation.


## Cinquième raccordement : programmation journalière des billetteries officielles

Le format observé sur la billetterie du Plan utilise un total annoncé, un titre LINE UP et des lignes datées avec des artistes séparés par des signes plus. Le lecteur exploite uniquement la page d'édition déjà revue, confirme les dates courantes, les jours de semaine et la cohérence du nombre de noms distincts. Aucune liste de noms, date ou quantité spécifique n'est codée en dur dans le lecteur. Les artistes sont transmis au Publisher additif existant et conservés dans le champ public lineup, sans inventer de concerts individuels ni de répartition de scènes. Les tests emploient 22 noms fictifs ; la vérification des octets réels et de la publication reste à effectuer après CI. Les tarifs et le GPS exact ne sont pas modifiés par cette voie.


## Sixième raccordement : tarifs par catégorie de public

Le lecteur de billetterie officielle revue accepte des prix explicitement associés à une durée et à un libellé de public (plein, réduit, adhérent avec son nom). Les six prix du format observé peuvent être encodés dans le champ price existant sous forme de tarifs annoncés, sans assimiler le tarif adhérent à un plein tarif ni affirmer une disponibilité. Le garde Publisher relit le format canonique et le rattachement de la source ; une catégorie absente n'est pas inventée. Trois tests synthétiques, aucune nouvelle requête ni écriture de catalogue. La lecture réelle reste à vérifier.


## Septième raccordement : point de salle partagé avec Concerts

Après la publication du centre communal, le Publisher peut relire l'adresse complète de l'édition courante sur la route officielle revue et comparer exactement salle, rue numérotée, code postal et commune au catalogue Concerts versionné. Seul un point de lieu nommé ou un centre indicatif de bâtiment documenté par un objet OSM est accepté ; le garde rejoue le plan géographique et conserve l'adresse administrative. Aucun GPS ajouté en dur. Le Jardin Moderne existe déjà dans le catalogue Concerts ; Le Plan n'y est pas encore référencé avec coordonnées. En cas d'absence, contradiction ou ambiguïté, le marqueur communal reste inchangé. Trois tests hors réseau. La carte ne doit pas assimiler ce point à l'entrée exacte du festival. La publication réelle reste à vérifier après CI.


## Huitième raccordement : retour d'une source Festivals vers Concerts

L'agenda de billetterie du Plan est également une source officielle de concerts individuels. Il rejoint le registre Concerts avec la rotation P2 et le lecteur générique existant (budget de trois fiches, aucune extension de cadence). Il ne donne aucun droit de publication. Les pages de concerts doivent toujours être reconnues par le collecteur puis indépendamment requalifiées ; une découverte de festival ne devient pas un concert individuel. L'adresse municipale est 1 avenue Louis-Aragon ; Acceslibre indique rue Louis Aragon. Le contrôle BAN/OSM devra lever cette divergence. Aucun point ou événement n'est ajouté au catalogue. Le statut de collecte effective reste à mesurer après CI et cycle réel.


## Neuvième raccordement : cohérence éditoriale après enrichissement

Contrôle de production du 14/12 : les deux éditions sont géolocalisées dans le catalogue et We Metal Fest porte 22 noms et six prix, mais le texte d'admission initial de la salle signale encore des coordonnées et tarifs à confirmer. Le Publisher peut désormais remplacer exactement ce couple de textes obsolètes, à partir de la preuve géographique déjà signée et vérifiable. Les tarifs et la programmation restent décrits dans leurs champs dédiés ; le centre indicatif de commune ou de bâtiment est explicitement distingué. Aucun GPS, date, prix, nom, source ou lastVerified n'est modifié par cette normalisation. Les notes éditoriales personnalisées restent intactes. Deux tests de régression couvrent les deux profils, l'idempotence et les preuves invalides.


## Dixième raccordement : fiches de billetterie Mapado pour Concerts

Le premier cycle réel du Plan a lu 4 pages (agenda et 3 détails), détecté 13 liens et extrait 0 candidat. La billetterie affiche des fiches individuelles sans Event structuré exploitable par le collecteur précédent. Le profil de découverte visible lit le couple date/heure de l'en-tête (français/anglais), le titre, la salle et le code postal affichés, les crédits de première partie et des indices de genre bornés à la description avant tarifs. Identité stable par identifiant de billetterie et date ; aucune date de festival, recommandation ou catégorie d'adhésion transformée en concert. L'heure musicale n'est retenue que si le début explicite concorde. Aucune nouvelle requête ni autorité de publication. Les preuves indépendantes du genre et du nouveau lieu restent à établir ; le raccordement au Publisher n'est pas revendiqué. Tests hors réseau et contrôle réel à suivre.


## Onzième raccordement : agenda OpenAgenda direct du lieu

Les fiches publiques du Plan figurent dans son propre OpenAgenda (`le-plan-91`), mais une interrogation ODS ciblée lieu+ville n'a retourné que quatre autres annonces syndiquées, pas Dynamite Shakers ni CHEST. Le moteur conserve les cinq recherches ODS nationales et ajoute une lecture facultative de l'API publique v2 : résolution du slug exact par le transport déjà utilisé pour P'tites Ondes, puis un agenda en rotation et deux pages maximum par cycle. Seules les métadonnées publiques de découverte deviennent des pistes OpenAgenda au format existant ; la contre-vérification UID et la géographie restent celles du Publisher. La clé publique `oa_pk_` existante est lue uniquement dans le job de confiance et n'est jamais imprimée. En son absence ou en cas d'erreur, les recherches nationales continuent. L'agenda du Plan est le premier slug configuré ; pas d'UID, d'artiste ou de date ajouté en dur. La voie de publication conserve la vérification historique existante ; disponibilité de la clé et rendement API réel à mesurer.


## Douzième raccordement : mesure complète de la collecte Concerts

Le premier cycle Mapado a effectivement extrait trois annonces en trois lectures au Plan (contre zéro auparavant). Le nouveau canal OpenAgenda direct doit être distingué du miroir ODS : les compteurs privés séparent le rendement ODS, le nombre de candidats directs et le gain incrémental sans doublons d'identifiant. Le bilan agrège également les quatre archives jusque-là omises du compteur global (OpenAgenda, transmissions Festivals, municipales et festivals publiés). Un état de couverture signale les rapports manquants ; aucun secret, URL d'événement ni nom d'artiste n'est copié dans ces nouveaux compteurs. Les redécouvertes sont des observations archivées, pas des événements distincts. Aucune modification du Publisher, du budget ou de la cadence.


## Treizième raccordement : variante de type de voie OpenAgenda

Le Plan : CHEST est tenu pour `ban_street_name_mismatch`. BAN donne 1 Rue Louis Aragon à 0,8046 en requête exacte contre 0,6853 pour une requête avenue. Recours limité aux événements OpenAgenda authentifiés, aux adresses numérotées et au seul type de voie : même nom, numéro, code postal, commune. Point source explicite proche, unique proposition BAN, seconde requête exacte au seuil inchangé, lieu OSM nominatif indépendant. Le Publisher recalcule depuis l'export original ; ni point BAN ni point source ne sont publiés comme coordonnées du lieu. Adresse canonique si toute la chaîne passe. Aucun lieu ajouté en dur ; le Plan reste à vérifier en production. Les annonces suivantes sur une salle déjà publiée restent à traiter si nécessaire.


## Quatorzième raccordement : reprise sur changement du vérificateur OpenAgenda

Le moteur de nouveaux lieux mémorise uniquement les échecs exacts de genre original manquant et de nom de voie BAN divergent, associés à l'identifiant de revue et à l'empreinte du code de vérification concerné. Au changement de ce code, une reprise anticipée au maximum remplace une revue du même groupe de priorité, sans augmenter le budget ni évincer la reprise d'une paire déjà proposée. Un groupe ne disposant que d'une revue conserve sa rotation ordinaire. Le dernier rapport ancien peut amorcer la mémoire seulement pour les identités exactement corrélées ; aucun historique absent n'est reconstitué. Toute reprise refait les vérifications et actualise l'empreinte, même en cas d'échec. Pas de nouvelle autorité, pas d'ajout de concert, aucune modification du Publisher.


## Quinzième raccordement : disponibilité de la géométrie OSM

Le dernier cycle Concerts compte trois rejets `OSM map unavailable or unsafe` sur six revues de lieux OpenAgenda. Le transport vérifie désormais l'enveloppe XML avant de décider que le serveur a répondu utilement : HTML HTTP 200, XML invalide, déclaration interdite et remarque d'erreur Overpass sont tenus pour indisponibilité, puis recours aux mêmes serveurs de lecture déjà autorisés. Les requêtes Overpass de cette voie ne demandent que les objets portant un nom et les nœuds de géométrie nécessaires ; aucun nom de candidat dans la requête. Une collection XML utilisable, même vide ou contradictoire, reste définitive. Nombre maximal de transports, rayon, seuil BAN et unicité du lieu inchangés. Aucun GPS ajouté ; cause exacte des rejets de production à confirmer lors d'une nouvelle revue.
