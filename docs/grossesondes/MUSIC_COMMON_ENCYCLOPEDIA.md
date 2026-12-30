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

## Règle éditoriale Hellfest et Motocultor (19 décembre 2026)

Les noms retenus par les cinq contrôles des archives historiques Hellfest et
Motocultor appartiennent à l'univers Grosses Ondes. La mémoire porte
`universeMembership.status=included`, la provenance des festivals et
`futureConcertResearchEnabled=true`, même sans genre ou identifiant numérique.
Les exclusions propres aux éditions, les graphies en réserve et les homonymes
ne sont pas contournés. Une appartenance nominale ne fusionne aucune identité,
ne valide pas une prestation historique ni une annonce de concert.

Les noms inclus rejoignent immédiatement les indices de navigation et de
découverte des pages officielles. La veille Ticketmaster ajoute jusqu'à six
recherches nominales par créneau existant, avec rotation déterministe, arrêt
sur HTTP 429 et nécessité d'une attraction de même nom. Les résultats suivent
le parcours privé existant de vérification des événements et des lieux.
Aucune permission de publication n'est ajoutée.

### Enrichissement éditorial

Modifier par PR le fichier `reviews/grossesondes-music-manual-editorial-profiles.json`.
Chaque entrée est indexée par le `festivalNameId` stable du nom d'archive.
Elle comporte `archiveName` et `facts`. Chaque fait est indépendant et contient
`value`, `sources` (URLs HTTPS) et `reviewedAt` (date ISO).
Les genres sont une liste de libellés, les identifiants sont validés et
attribuables à une seule entrée. Ne renseigner que des faits vérifiés, avec
des sources directement pertinentes pour la bonne identité. Les collecteurs
n'écrivent jamais dans ce fichier. La projection privée `manualProfile`
garde les faits distincts des hypothèses des annuaires et reste stable lors
des enrichissements automatiques. Une correction humaine se fait dans le
registre dédié, dont la version Git épinglée est lue lors du prochain cycle.

### Admissions éditoriales indépendantes

Le registre dédié `reviews/grossesondes-music-manual-editorial-admissions.json`
consigne une appartenance décidée humainement et sourcée, même lorsqu'un artiste
n'est pas dans une archive Hellfest/Motocultor. La clé nominale stable existante
est conservée pour la compatibilité des mémoires, sans inventer de festival.
Les faits sourcés sont tenus dans le registre manuel de profils existant.
Le retrait d'une admission et de ses faits se fait ensemble par PR.
Cette appartenance ouvre la recherche des concerts, pas leur publication :
un homonyme, une date, un lieu, une annulation ou un doublon restent contrôlés
indépendamment. Aucune cadence ni budget n'est modifié.

### Brutal Assault — revue complémentaire des programmes historiques

Le lot est limité aux libellés lisibles présents à la fois dans les programmes
de l'organisateur et dans l'artefact de recherche CC BY-SA immuable. Aucun
rapprochement approximatif, acte annulé identifié, animation non musicale ou
programme de scène périphérique non qualifié n'est promu. Les dates, URLs et
listes sont épinglées ensemble par SHA-256. La couverture reste partielle.
Les programmes annoncés ne constituent pas une preuve de prestation effective.

| Édition | Libellés retenus | Preuve |
| --- | ---: | --- |
| 2017 | 78 | running order de l'organisateur reproduit par Shoot Me Again |
| 2018 | 100 | visuel de répartition par jour de l'organisateur reproduit par Antichrist Magazine |
| 2019 | 14 | annonce officielle des changements du 05/08/2019 |
| 2022 | 122 | running order officiel et confirmation officielle des dates |
| 2024 | 112 | répartition officielle des groupes par jour, hors présoirée |
| 2025 | 104 | running order officiel, hors présoirée |

Les deux reproductions anciennes sont consultables via les articles datés et
leurs visuels : 
- 2017 : https://www.shootmeagain.com/stock/matthiasbertrand/20229112_1490420684348997_2102867500353236023_n.jpg
- 2018 : https://antichristmagazine.com/wp-content/uploads/2018/07/BA_band_all.jpg

Pour 2022, la source de recherche indique le 10–14 août ; l'organisateur
confirme le 9–13 août (https://brutalassault.cz/en/a/286/tickets-info).
L'artefact brut n'est pas réécrit. Le registre de revue contient la date
corrigée ; le lien de preuve est conservé dans cette note. Les autres graphies divergentes restent en
recherche, sans correction silencieuse ni fusion d'identités.

530 mentions, 447 références nominales distinctes, 62 nouvelles références
dans le corpus de test cumulé (5 055 → 5 117). La projection Concerts ouvre
la recherche pour ces références sans autoriser la publication d'événements.
Ce résultat n'est pas une mesure de la persistance de la mémoire privée.

### Brutal Assault — complément 2009–2016

Les archives de presse contemporaines reproduisant les annonces et programmes,
les métadonnées textuelles de la chaîne officielle (2014) et le visuel
officiel reproduit par HARD FORCE (2015) sont recoupés uniquement avec les
libellés exacts, à la casse près, de l'artefact de recherche légalement
réutilisable. Les annonces restent partielles et ne prouvent pas que les
prestations ont eu lieu. Les annulations connues et les graphies non
concordantes ne sont pas promues.

| Édition | Libellés | Preuve |
| --- | ---: | --- |
| 2009 | 51 | Rockmetal.pl, répartition officielle par jour, 15/07 |
| 2010 | 60 | Rockmetal.pl, programme de l'organisateur, 06/08 |
| 2011 | 65 | Poslouchej.net, fiche et programme d'époque |
| 2012 | 44 | Metal Centre, annonce du 04/07 |
| 2013 | 50 | Metal.de, liste provisoire du 13/05, source Brutal Assault |
| 2014 | 65 | description d'une vidéo publiée par Brutal Assault le 16/07 |
| 2015 | 47 | HARD FORCE, affiche reproduite le 23/07 |
| 2016 | 73 | Rockmetal.pl, programme actualisé du 03/08 |

La date de début 2012 est corrigée au 8 août dans le registre revu selon
l'annonce du 4 juillet (https://www.metalcentre.com/2012/07/brutal-assault-vol-17-9240/),
contre le 9 dans l'artefact immuable. Pour 2013, les exclusions sont
corroborées par https://kronosmortus.com/hirek/hot-news-rotations-on-brutal-assault-roster/
et l'annonce Metal.de ; pour 2015, par
https://metalshockfinland.com/2015/07/21/brutal-assault-2015-annouce-line-up-changes-latest-adds-and-complete-day-schedule/.
Le visuel 2015 est consultable sur
https://hardforce.com/img/uploads/Posts/2015/07/HardForce-blog-910.jpg.
Les annulations 2016 Electric Wizard et Terror sont explicitement signalées
dans l'article du 3 août. Aucun contenu audio ou visuel n'est importé.

455 mentions, 361 références nominales distinctes, 36 nouvelles références
dans le corpus de test cumulé (5 117 → 5 153). Dans l'audit hors réseau,
5 149 / 7 406 références historiques sont désormais admissibles ; 2 257
restent en attente. Aucun événement n'est proposé à la publication.

### Brutal Assault — complément 2002–2008

Les annonces et les horaires d'époque sont recoupés avec les libellés de
l'inventaire CC BY-SA immuable, à la casse près, sans rapprochement approximatif.
La couverture est partielle et une programmation ne prouve pas une prestation.

| Édition | Libellés | Preuve |
| --- | ---: | --- |
| 2002 | 56 | Incipitum, annonce de l'organisateur |
| 2003 | 58 | MarastMusic, entretien avec Martin Shindy et programmation |
| 2004 | 53 | Incipitum, bilan et programmation d'époque |
| 2005 | 33 | Incipitum, horaires de programmation |
| 2006 | 46 | Metalopolis, guide et horaires |
| 2007 | 33 | Fobiazine, horaires actualisés du 31/07 |
| 2008 | 38 | Incipitum, horaires de programmation |

Le rapprochement de 2004 est conforté par
https://www.fobiazine.net/article/503/brutal-assault-2004 ; celui de 2008
par https://www.incipitum.sk/REPORTS/0808ba3.htm. Les annulations 2007
Cephalic Carnage, Poison Idea et Carnival in Coal sont signalées sur
https://www.metalopolis.net/news/17240/BRUTAL-ASSAULT/ ;
aucune n'est promue pour cette édition. Les libellés barrés, fusionnés ou
divergents ne sont pas corrigés automatiquement. Les éditions 1999–2001
restent en recherche faute de corroboration contemporaine suffisante ;
1996–1998 restent sans dates exactes validées.

317 mentions, 246 références nominales distinctes, 98 additions nettes
dans le corpus de test cumulé (5 153 → 5 251).
L'audit hors réseau retrouve 5 247 / 7 406 références historiques
admissibles et 2 159 en attente. L'éligibilité Concerts est testée sans
authentifier artificiellement les identités ni autoriser la publication.
Ces chiffres ne mesurent pas la persistance de la mémoire privée.

### Wacken — sources historiques complémentaires et coexistence des preuves

Une édition peut désormais garder plusieurs sources revues : chaque ligne
doit être intégralement épinglée (SHA-256, dates, source et liste) et avoir
une URL distincte. Un doublon non revu, une source identique ou un libellé
modifié déclenche toujours le rejet. La preuve antérieure n'est ni remplacée
ni réattribuée. Le registre de recherche CC BY-SA reste immuable.

| Édition | Libellés | Preuve |
| --- | ---: | --- |
| 2000 | 58 | metal.de, répartition officielle des groupes par jour (4–5 août uniquement) |
| 2010 | 82 | Festival Today, journal officiel Wacken du 5 août, programme |
| 2023 | 75 | Wacken United, magazine et programme des 4–5 août, p. 22 |

L'annonce 2000 contient une présoirée le 3 août, hors dates de l'inventaire
épinglé ; elle n'est pas importée. Les annulations 2000 sont documentées
par https://www.metalmaidens.com/WOA2000.htm (Annihilator, Overkill,
Testament, Thin Lizzy, Cradle of Filth, Witchfynde). Pour 2010, Kataklysm est exclu d'après
https://blabbermouth.net/news/kataklysm-explains-wacken-open-air-cancellation.
L'organisateur confirme une modification du programme le mercredi 2 août
2023 (https://s.wacken.com/en/news-details/programmaenderung-mittwoch/) :
cette nouvelle revue est donc limitée aux vendredi et samedi. Les anciennes
admissions du poster restent intactes. Anthrax et Schandmaul restent exclus.
Le PDF 2025 n'est pas utilisé, sa lecture automatisée s'étant révélée
incohérente. Aucun rapprochement approximatif, animation ni prestation
effective n'est authentifié.

215 mentions, 207 références nominales distinctes, 54 additions nettes
(5 251 → 5 305). Audit hors réseau : 5 301 / 7 406 historiques admissibles,
2 105 en attente, dont 932 au Wacken. Les chiffres décrivent le corpus
et non la persistance de la mémoire privée.

### Wacken — finales internationales Metal Battle (archives historiques)

Le registre officiel de W:O:A Metal Battle, https://www.metal-battle.com/line-up/?ba_view=list,
consulté le 30 décembre 2026, affiche 505 entrées historiques (2004–2019,
2022–2026), plus une entrée 2027 exclue de cette revue. Cette archive est
rétrospective, non exhaustive. Seule l'intersection nominale exacte (casse
ignorée, ni alias ni rapprochement approximatif) avec les inventaires CC BY-SA
immuables est promue. Les cinq éditions sans intersection restent inchangées.
Les dates sont celles de l'édition de rattachement, pas les dates de passage
sur scène ; une sélection en finale internationale constitue une preuve
d'appartenance musicale, pas une preuve de prestation effective.

16 éditions, 349 mentions et références nominales distinctes, 263 nouvelles
références éditoriales nettes (5 305 → 5 568). Audit hors réseau :
5 564 / 7 406 références historiques admissibles, 1 842 en attente, dont
669 pour le Wacken (contre 932). Le registre de recherche et les preuves
précédentes sont conservés sans écrasement. Les genres déclarés et pays
représentés sont des pistes d'enrichissement, pas des faits authentifiés sur
l'identité ou le pays d'origine. Les références sont éligibles à la recherche
Concerts sans publication automatique. Ces nombres ne prouvent pas la
persistance en production ni le nombre d'identités uniques authentifiées.

### Motocultor 2026 — admission sélective de l'archive officielle existante

L'édition du 13–16 août 2026 figure déjà dans l'historique public avec le
programme de l'organisateur (110 noms). Elle ne figurait pas dans le corpus
éditorial validé, contrairement aux éditions 2010–2025. Aucun fichier public
n'est changé. La ligne d'origine est épinglée entièrement et seules les 26
références encore en attente, revues individuellement, sont promues.

Corroboration : programme publié le 19 février 2026
(https://www.radiometal.com/article/le-motocultor-festival-devoile-laffiche-finale-de-son-edition-2026,539069)
et inventaire rétrospectif
(https://www.setlist.fm/festival/2026/motocultor-festival-2026-3d529e7.html).
Les variantes graphiques (Bruit≤, Hrafngrimr, Heavy // Hitter, Steve'n'Seagulls,
Komodrag & The Mounodor) ont été contrôlées dans le contexte de la même édition,
sans règle de rapprochement approximatif. Les deux plateaux ponctuels
Celkilt x Bagad Ar Meilhoù Glaz Quimper et Svinkels Family & Friends restent
à qualifier séparément ; aucune annulation (dont Vader) n'est promue.
Le nouveau mécanisme refuse tout changement de ligne source jusqu'à une
nouvelle revue, sans effacer les observations originales de recherche.

14 fiches officielles 2026 apportent des libellés genre/pays au registre
festival-artist-evidence. Ces faits restent liés au nom ET à l'édition
validée, ne fusionnent pas les homonymes et ne sont pas des preuves de logo,
d'identité externe ou de concert. 26 additions nettes dans le corpus
cumulé (5 568 → 5 594) ; 5 590 / 7 406 historiques admissibles, 1 816 en
attente, dont 2 au Motocultor. Les résultats restent hors réseau, sans
persistance privée ni cycle de production forcé.

### Wacken 2026 — annonces officielles et recoupement rétrospectif

Les 85 références Wacken 2026 encore en attente sont examinées en croisant
l'archive immuable, 14 annonces et fiches individuelles officielles datées,
et le registre rétrospectif https://www.setlist.fm/festival/2026/wacken-open-air-2026-3bd53810.html.
Les 44 libellés retenus figurent dans les trois ensembles pour les dates
29 juillet–1er août. Les graphies des archives sont conservées ; les
variantes ambiguës (Specrtal Wound, Blanket Hilkl, Bear Me Creary) ne sont pas
corrigées par rapprochement automatique. La source officielle du 11 mars
(49 nouvelles formations) est lisible via son index public et son résultat
mis en cache ; l'ouverture directe n'a pas abouti lors de la revue.

Les concerts du 26–28 juillet sont hors dates épinglées ; les animations,
projets électroniques sans preuve musicale compatible et cas périphériques
restent en attente. Les formations de reprises identifiées comme groupes
constitués (Megalive, Ragetrack, Mother, Ozzyfied, Acoustic Steel) sont admises
sans confusion avec leurs modèles. Les annonces de retrait de President,
Nothing More, Of Mice & Men et Nita Strauss ne sont pas utilisées comme
preuves de participation. Aucune prestation individuelle n'est authentifiée.

44 additions nettes, 14 nouvelles lignes indépendantes épinglées ; 5 594 →
5 638 références éditoriales dans le corpus complet. Trois profils
supplémentaires (Diabolisches Werk, Give Me Rain, The Hebridean Sheep) sont
enrichis à partir de leur fiche officielle genre/pays, sans identifiant
externe authentifié ni logo. Les mémoires, sources et profils précédents
restent intacts ; aucun cycle de production n'est forcé.

### Wacken 2025 — complément des annonces officielles

17 références jusqu'ici en attente sont retenues : elles figurent dans
l'archive épinglée, sept annonces de l'organisateur et le registre
rétrospectif https://www.setlist.fm/festival/2025/wacken-open-air-2025-1bd58d98.html
du 30 juillet au 2 août 2025. Les sept lignes indépendantes sont épinglées
intégralement ; aucun rapprochement approximatif n'est introduit.
Les annonces des scènes Wackinger, LGH et Wasteland ainsi que les annonces
de l'Avent 2024 et de la prévente corroborent les noms choisis. Voir les
URL exactes dans le registre des éditions revues.

La graphie The Feelgood McLouds est retenue (et non la seconde graphie
Feelgood Mclouds). Les seuls concerts avant le 30 juillet, les animations,
les prestations de lecture et les formations dont le rapprochement ou
le périmètre reste incertain ne sont pas promus. Aucune prestation n'est
authentifiée par cette revue et aucun identifiant externe n'est attribué.

Cinq profils genre/pays sont enrichis à partir des annonces officielles :
Helsott, Istapp, Charles the Goat, Lake Malice et Lakeview. La ville est
également renseignée pour deux d'entre eux. Aucun logo n'est revendiqué.
Audit hors réseau cumulé : 5 638 → 5 655 références éditoriales ;
5 651 / 7 406 historiques admissibles, 1 755 en attente, dont 607 Wacken
toutes éditions et 45 rattachées à 2025. Ces chiffres ne prouvent pas
la persistance privée. Aucune modification du catalogue public ni
déclenchement manuel d'un cycle.

### Wacken 2018 et 2024 — contre-vérification des programmations

18 références encore en attente sont promues après revue : 14 pour 2018
et quatre pour 2024. En 2018, le programme indépendant détaillé
(https://rot.brainscorch.net/?c=RunningOrder&f=66&t=default) et l'annonce
officielle du 30 mai sont recoupés avec l'archive épinglée et le registre
rétrospectif https://www.setlist.fm/festival/2018/wacken-open-air-2018-6bd7f632.html.
Les dates épinglées sont du 2 au 4 août ; les seuls concerts recensés le
1er août ne sont pas promus, même si ce préprogramme figure au registre
rétrospectif. La programmation seule ne certifie pas la prestation.

En 2024, les annonces officielles de Pâques et de la Saint-Valentin
sont recoupées avec le registre du 31 juillet au 3 août
(https://www.setlist.fm/festival/2024/wacken-open-air-2024-23d44433.html).
Le programme solo de Gene Simmons est explicitement annoncé par le festival,
et le registre rétrospectif identifie son groupe d'accompagnement ; le libellé
historique Gene Simmons est conservé sans fusion avec Kiss. Metaklapa
et Black Sabbitch sont des formations de reprises distinctes des artistes
qu'elles reprennent. Les graphies Chuan Tzu et Chuan-Tzu décrivent ici
la même entrée déjà prise en compte dans le lot 2018, sans seconde admission.

Trois profils sont complétés à partir des sites officiels des artistes :
The Privateer (Allemagne, folk/heavy metal), Ingrimm (Allemagne,
Regensburg, medieval metal) et Metaklapa (Croatie, metal a cappella).
Les entrées périphériques, animations et références sans recoupement
suffisant restent en attente. Aucun identifiant externe ni logo authentifié.
Audit complet hors réseau : 5 655 → 5 673 références éditoriales,
5 669 / 7 406 historiques admissibles, 1 737 en attente dont 589 Wacken
toutes éditions, 43 rattachées à 2018 et 27 à 2024.
