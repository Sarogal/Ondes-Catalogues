# ONDES — Collecte de communiqués professionnels

## Périmètre du socle (phase 1, inactif)

Code partagé : `scripts/ondes_mail_collector.py`. Aucun workflow planifié, aucune
connexion réelle, aucun envoi, aucune écriture dans la boîte ou le Publisher.

- Infomaniak IMAPS : mail.infomaniak.com:993, certificat et nom d'hôte vérifiés.
- INBOX en lecture seule, UID SEARCH borné et BODY.PEEK partiel, limite 512 kB.
- Un état SQLite local persistant, privé et lié à l'application et à une clé HMAC.
- Premier démarrage explicitement choisi : historique ou nouveaux messages.
- UIDVALIDITY changé : reparcours borné, empreintes antérieures conservées.
- Transaction atomique observations + reçus + curseur ; aucune avance sur erreur.
- Verrou Linux non bloquant par fichier d'état, couvrant connexion, collecte et commit ; libération à la fermeture ou après crash. Pas de verrou distribué à ce stade.
- Déduplication exacte des octets MIME, même après changement d'UID.
- Indices éditoriaux texte/date, expéditeur pseudonymisé (non authentifié).
- Aucun corps, objet, adresse expéditeur, URL ou pièce jointe conservé dans
  cet état ; aucun lien ouvert ni pièce jointe décodée.
- Rapports agrégés, aucune publication autorisée. Les pièces jointes et
  messages trop volumineux nécessitent un traitement futur.

## Isolation obligatoire au déploiement

| Application | Compte IMAP | Futur circuit privé |
| --- | --- | --- |
| Grosses Ondes | contact@grosses-ondes.fr | Sarogal/GrossesOndes : Concerts, Festivals |
| P'tites Ondes | contact@ptitesondes.fr | Sarogal/PtitesOndes : Sorties |

Les mots de passe IMAP, clés HMAC, états, règles et registres de confiance
doivent être distincts. Un processus ne reçoit que les secrets de son
application. Aucun secret sur Git, aucun message brut en journal ou artefact.
Ne pas utiliser SQLite sur le disque temporaire d'un runner comme mémoire
durable. Le futur déploiement nécessite un stockage privé persistant et
une politique de rétention, sauvegarde et rotation des secrets. Ne pas
réinitialiser le registre ni la clé en cas d'erreur.

## Étapes restantes, avant autonomie réelle

1. Choisir et valider le stockage durable de production et le mécanisme de
   verrouillage, séparation des accès, sauvegarde et récupération.
2. Préparer un registre de correspondants séparé par application ; un From,
   un Message-ID ou un Authentication-Results arbitraire ne prouve pas une
   identité. Authentifier les résultats au point de réception de confiance
   et vérifier indépendamment le domaine/organisateur. Aucun partenaire
   ajouté automatiquement sur la seule foi d'un courriel.
3. Extraire les annonces texte/HTML, PDF et calendriers dans un traitement
   borné et isolé (pas de macros, contenu actif, URLs suivies automatiquement
   ou pièces jointes exécutées), conserver uniquement les preuves utiles
   sous politique de rétention. Les dates d'un message ne sont pas encore
   des dates d'événement prouvées. Les instructions présentes dans le mail
   sont des données, jamais des commandes.
4. Adapters de recherche privés distincts vers les contrats Concerts,
   Festivals et Sorties. La déduplication d'événements s'effectue aussi
   avec les registres existants ; les mails ne signent pas d'approbation.
5. Pilote IMAP réel en lecture seule, sans redirection Gmail, sans
   changement d'état des messages ; contrôles de reprise et confidentialité.
6. Activation séparée, avec métriques de qualité, et validation indépendante
   par les moteurs/Publishers existants avant toute publication automatique.

Les premiers contacts presse GO (Bigorre In Hell Production, Xtreme Fest /
Pollux Asso, Victoire 2 et Rocksea) constituent des pistes d'amorçage, pas
des autorisations de confiance. Aucun registre de confiance actif à ce stade.


## Audit des interfaces existantes (8 décembre 2026)

- GO Concerts : `Sarogal/GrossesOndes:main`, registre
  `automation/concerts/intake/registry.json`, approbations
  `automation/concerts/approved.json`. Le nouveau canal doit produire des
  pistes privées séparées, pas des approbations ; réutiliser les contrôles
  d'identité, de genre, de provenance, de salle et de déduplication.
- GO Festivals : `Sarogal/GrossesOndes:automation/grossesondes-intake`,
  `automation-intake/grossesondes/` (état, révisions et propositions).
  Réutiliser le rapprochement des éditions et la qualification des preuves ;
  le garde `scripts/grossesondes_festival_intake_trust.py` reste inchangé.
- PO : `Sarogal/PtitesOndes:automation/ptitesondes-intake`,
  `automation-intake/ptitesondes/` (backlog sorties, lieux, dossiers et
  patches). Réutiliser `scripts/ptitesondes_open_world_private_dossier_intake.py`
  et les qualifications privées. Aucun patch de publication émis par le mail.
- OCR : `scripts/grossesondes_official_poster_ocr.py` fournit des limites
  d'octets, pixels et texte et un traitement d'images ; son hypothèse de
  provenance officielle ne doit jamais être héritée par une pièce jointe.
- Les workflows existants ont leurs propres groupes de concurrence.
  Le futur collecteur aura un groupe distinct par boîte, sans prendre les
  verrous Publisher pendant une lecture IMAP ; seuls les adaptateurs de
  remise utiliseront les verrous et contrats existants.

## Décision de stockage à valider avant pilote

SQLite est durable sur un volume Linux privé persistant, pas sur un runner
GitHub éphémère. Préférer un stockage mutable isolé pour les preuves,
la quarantaine et les durées de rétention, avec sauvegardes chiffrées et
restauration testée. Les branches privées Git existantes conviennent aux
pistes d'événements déjà explicitement publiques et minimisées, pas aux
mails bruts ou données à purge obligatoire (historique Git). Ne pas
committer la base SQLite, ses journaux ni les pièces jointes. Aucun serveur
persistant adapté n'a encore été validé ; aucune dépense engagée. Si une
solution de checkpoint distant est retenue, tester les mises à jour
atomiques conditionnelles, les conflits, la reprise et la purge avant accès
réel. La purge inclura aussi sauvegardes et journaux selon leur rétention.

## Restrictions de développement

Le cahier des charges complet impose : branche dédiée et fixtures uniquement ;
pas de fusion sans autorisation explicite, même si les tests sont verts ;
pas de scheduler, variable, workflow existant désactivé, publication,
modification d'application ou de tâche automatique, ni dépense. Aucun accès
réel avant le lot 7 et la configuration séparée des secrets d'appareil.

La phase 1 ne conserve que des indices de dates et empreintes ; elle ne
qualifie pas encore un communiqué, n'authentifie pas l'expéditeur, ne
garantit pas la reconnaissance des embargos et ne sait pas isoler toutes
les données personnelles des enfants dans le flux MIME. Elle ne doit donc
pas être exécutée sur les boîtes réelles. Le futur parseur devra écarter
ces contenus sans persistance, et n'autoriser que les champs événementiels
publics explicitement vérifiés vers les adaptateurs.


## Lot 3A — classification et extraction textuelle (branche de développement)

`scripts/ondes_mail_content.py` est indépendant d'IMAP et des Publishers.
Il analyse les parties texte et HTML dans une enveloppe MIME bornée, sans
accès réseau ni rendu de contenu actif. Les textes HTML visibles sont
extraits sans attributs, scripts, styles, ressources distantes ou URL.
Les alternatives MIME sont examinées aussi pour détecter les restrictions.
Les dates ISO, JJ/MM/AAAA et françaises explicites (année obligatoire),
ainsi que les horaires, restent des indices non appariés : ni date de
concert certifiée, ni preuve d'artiste, de salle ou de publication.

Classification : `discovery_hint`, `unclassified`, `ignored`,
`attachment_review`, `quarantined`. Réponses automatiques et spam
signalé sont ignorés ; conversation/renvoi ambigu, embargo explicite,
indicateur de confidentialité enfant, modification d'événement non vérifiée,
MIME imbriqué, document non supporté et dépassement des limites sont retenus.
Les marqueurs textuels sont conservateurs mais incomplets : leur absence
ne prouve jamais le caractère public d'un message. La quarantaine ne
conserve que des codes fixes, sans dates, horaires ni identifiant expéditeur.

Les PDF, JPEG/PNG/WebP et ICS ne sont pour l'instant qu'inventoriés par MIME.
Une pièce jointe non analysée empêche toute promotion en piste issue du
texte. Les archives/exécutables sont retenus sans décompression ni exécution.
Le traitement sécurisé des documents (signatures réelles, limites, sandbox,
OCR, événements ICS et réexamen des reçus) reste à réaliser.

L'état reste local et non activable en production ; aucun corps de mail
ou extrait libre n'est persisté. Les empreintes HMAC sont des identifiants
pseudonymisés, pas une anonymisation irréversible. Les rapports restent
agrégés. Aucun lien suivi, aucune approbation, aucun accès réel.
Tests uniquement sur fixtures synthétiques. Le lot 3A ne constitue pas
encore une qualification événementielle, une politique de purge complète,
ou un registre de confiance. Les restrictions de fusion restent absolues.


## Lot 3B — prototype PDF et images (non raccordé à IMAP)

`scripts/ondes_mail_documents.py` vérifie les signatures PDF, JPEG, PNG
et WebP et le plafond actuel de 512 kB avant toute invocation. Un document
est traité exclusivement par le worker local `ondes_mail_document_worker.py`,
via une commande Bubblewrap fixe (namespace réseau isolé, environnement
effacé, fichiers d'entrée et code sélectionné en lecture seule, sans montage
du dépôt complet, du home ou des secrets). Pas de repli sur le parseur hôte.

PDF : Poppler pdfinfo/pdftotext, document non chiffré, maximum six pages.
Image : réutilisation des fonctions de validation raster et parsing TSV du
moteur Festivals, Tesseract local fra+eng, une passe, sans cache OCR.
Le worker limite mémoire, CPU, taille des fichiers et des résultats ; le
lanceur impose un délai total de 40 secondes. Les erreurs sont réduites
à des codes fixes. Le texte transitoire n'est ni retourné dans le résultat
ni conservé dans l'état ; seuls des indices non appariés restent possibles
en statut attachment_review. Tout indice de restriction, confidentialité
enfant ou modification d'événement reste retenu. OCR de confiance faible
retenu. Aucun résultat n'autorise une publication.

Les tests du lot portent sur des fixtures synthétiques et des appels
simulés, pas sur l'exécution effective du sandbox ou des outils natifs.
La disponibilité de Bubblewrap, Poppler, Pillow, Tesseract et des modèles
fra/eng reste à vérifier dans une image Linux minimale sans secrets dans
les répertoires système montés. Vérifier réellement l'isolement réseau,
système de fichiers et processus, les limites et le comportement face à
des PDF actifs ou malformés, aux images et aux interruptions avant de
traiter des données réelles. Un PDF scanné sans texte reste retenu ;
l'OCR des PDF scannés, le décodage MIME borné des pièces jointes,
le réexamen des reçus et la déduplication documentaire restent à faire.
L'IMAP ne déclenche pas ce prototype. Aucun changement de production.


## Lot 3C — prototype calendrier ICS (non raccordé à IMAP)

`scripts/ondes_mail_calendar.py` accepte un sous-ensemble strict d'iCalendar
2.0 : événements VEVENT explicites, dates entières et horaires UTC ou
Europe/Paris, DTEND cohérent, UID pseudonymisé par application et clé HMAC,
SEQUENCE non négatif. La date de fin d'un événement sur la journée entière
reste exclusive ; aucune heure fictive n'est créée. Les heures locales
ambiguës ou inexistantes lors d'un changement d'heure sont retenues.
Une programmation peut contenir jusqu'à 40 événements distincts, dans
128 kB et 2000 lignes au maximum.

Les invitations, informations de participants, récurrences et exceptions,
fuseaux personnalisés, alarmes, pièces jointes intégrées, calendriers privés,
annulations ou reports non vérifiés sont retenus. Aucun lien suivi,
aucune expansion de récurrence ni modification de calendrier ou de catalogue.
Un seul événement présentant une restriction met l'ensemble du document
en quarantaine sans restituer de dates. Les champs libres, UID brut,
lieux, titres, descriptions et URLs ne sortent pas du parseur.
Les événements hors périmètre éditorial sont comptés sans restituer leur
identifiant ou dates. Le statut PUBLIC ou CONFIRMED n'est pas une preuve
d'autorité ni une autorisation de diffusion.

L'empreinte UID et SEQUENCE permettent une future comparaison des versions,
mais l'UID est fourni par une source non authentifiée : il ne peut servir
seul à rapprocher deux organisateurs ou modifier un événement existant.
Le futur registre devra lier l'identité à l'organisation authentifiée,
vérifier les versions et traiter les conflits ou régressions sans publication.
Ce prototype ne construit pas encore de candidats complets : extraction
nominative et géographique, liens officiels vérifiés, tournées textuelles,
déduplication inter-sources et raccordement MIME sont toujours à réaliser.
Les tests utilisent exclusivement des calendriers fictifs. Aucun changement
de production ni activation de collecte.


## Lot 3D — extraction nominative explicite (simulation privée uniquement)

`scripts/ondes_mail_event_blocks.py` reconnaît les annonces dont chaque bloc
est autonome et composé de champs explicitement étiquetés. Les blocs sont
séparés par une ligne vide. Aucun héritage implicite d'un champ de tournée,
aucune association par simple proximité entre dates et salles, aucun choix
par défaut d'un artiste, d'un tarif ou d'une tranche d'âge. Un bloc
incomplet, ambigu, dupliqué avec des valeurs contradictoires ou hors
périmètre ne devient pas un événement approuvé. Les doublons strictement
identiques au sein du même document sont comptés une seule fois.

Champs proposés : type GO Concert/Festival ou PO Sortie/Lieu permanent,
artistes nommés, titre, édition, date/début/fin, horaire, salle, adresse,
commune, code postal, organisateur, tarif exact en centimes EUR, âge
explicite en années, mode de réservation. Les liens HTTPS ne donnent
qu'un indicateur de présence syntaxique ; URL brute non restituée,
aucune résolution ou lecture réseau. Les données sont des revendications
du message, pas des preuves d'identité, de genre, de géographie ni de
publicité. Un lieu permanent ne reçoit aucune date fictive.

ATTENTION : contrairement au socle IMAP minimisé, ce module de simulation
peut retourner des noms et des champs libres transitoires. Il ne doit pas
être branché au stockage, aux logs, aux moteurs ou aux mails réels.
Les heuristiques de confidentialité sont incomplètes ; une vérification
explicite des droits de diffusion et des données personnelles reste
obligatoire. Les restrictions explicites, contacts privés détectables,
changements d'événements et champs hors contrat mettent l'ensemble de
l'entrée en quarantaine sans restituer de candidats.

Reste à prendre en charge les communiqués rédigés en prose, les tableaux
de tournées, les programmations journalières, les formats de tarifs et
d'âges complexes, les liens publics attestés et l'enrichissement des
événements ICS. Le raccordement au moteur MIME, la déduplication
inter-sources, l'authentification et le stockage durable restent séparés.
Tests exclusivement fictifs ; aucune nouvelle dépendance payante.
Aucun déploiement, scheduler ni fusion autorisés.


## Lot 3E — orchestration MIME (simulation synthétique)

`scripts/ondes_mail_mime_pipeline.py` assemble les analyseurs texte/HTML,
PDF/images, ICS et blocs événementiels explicites. Entrée maximale
512 kB, profondeur MIME 12, 64 parties, quatre pièces jointes au maximum,
384 kB cumulés après décodage. Contrôle des en-têtes MIME, refus des
messages imbriqués et multipart inconnus, vérification des encodages
Base64/quoted-printable et 7bit/8bit/binary, des noms de fichiers et
signatures avant tout appel à un parseur documentaire. Les doublons
binaires sont évités au sein du message seulement ; un même contenu
déclaré avec deux types incompatibles est retenu.

Une restriction du corps, un document non analysable, une annulation
non vérifiée ou un embargo dans une pièce jointe bloque toute restitution
partielle des autres éléments. Les messages ignorés ne déclenchent
pas les parseurs. Le résultat ne contient que des compteurs et des
codes fixes, aucun nom d'artiste, adresse, expéditeur, URL, UID brut
ou extrait libre. Le texte en présence de documents conserve la
prudence de l'analyseur initial : il n'est pas promu en piste textuelle
simple. L'extracteur nominatif n'est utilisé que sur un unique corps
texte commençant par un champ Type explicite ; aucun croisement entre
alternatives ou fragments. La chaîne ne démontre ni l'authenticité,
ni la publicité des annonces, ni l'absence de données personnelles.

Les neuf tests de cette étape utilisent exclusivement des fixtures
synthétiques et des appels documentaires simulés. Le prototype
n'est pas raccordé à IMAP ni à un stockage persistant. Il ne transmet
aucun candidat aux moteurs. Les tests natifs d'isolement documentaire,
la prise en charge des PDF scannés, l'extraction en prose, la déduplication
inter-messages et la requalification durable des pièces jointes restent
à réaliser. Les restrictions de fusion et de production sont inchangées.


## Lot 4A — registre d'identité des organisateurs (simulation privée)

`scripts/ondes_mail_organizers.py` utilise l'état SQLite local lié à
l'application et à sa clé. Initialisation administrative explicite,
transactions atomiques, historique ordonné avec chaînage HMAC et tête
de registre, vérification à chaque lecture/écriture. Cela détecte
notamment une modification non authentifiée ou une troncature dont la
tête n'a pas été modifiée ; ne protège pas contre la suppression,
la restauration d'un ancien état complet ou la compromission du secret
et de l'administrateur. Une ancre externe et la politique de rétention
restent à concevoir avant production.

Contrat : identifiant, nom, alias, site HTTPS, domaines exacts,
adresses exactes, type adapté à GO/PO, périmètre et sources officielles.
L'inscription crée uniquement un candidat de niveau 0. Une opération
administrative distincte consigne une vérification indépendante
(méthode, date, empreinte de référence) et permet un niveau d'identité 1.
Le vérificateur doit couvrir l'identité et l'ensemble des coordonnées
déclarées ; ce module ne démontre pas la véracité de la référence.
Révocation persistante, pas de réactivation automatique, pas de
changement de coordonnées implicite, pas de partage entre applications,
pas de collision d'adresses exactes entre organisations.
Le registre ne possède pas d'interface de modification accessible aux
analyseurs mail ; l'API d'administration est réservée au futur processus
de confiance, dont les droits effectifs restent à isoler au déploiement.

Une correspondance From exacte est seulement une piste d'identité :
ni la lecture du registre, ni un en-tête Authentication-Results
ne produisent senderAuthenticated=true. Aucun niveau 2/3 implémenté.
Les futurs contrôles de provenance devront partir d'une attestation
fiable du point de réception, liée au message et à l'identité,
avec SPF/DKIM/DMARC alignés lorsque disponibles et fiables.
Ne jamais croire un en-tête fourni arbitrairement par l'expéditeur.
Le registre reste séparé des autorisations de diffusion et des preuves
d'événement, et toutes les sorties interdisent la publication.

Neuf tests avec organisations fictives couvrent notamment l'inscription,
la distinction identité/authenticité, la révocation après réouverture,
la séparation GO/PO, les collisions, les preuves invalides et la
corruption de l'historique. Aucun contact réel n'est committé ni inscrit.
Les coordonnées réelles fournies par l'utilisateur seront des candidats
à vérifier dans le futur stockage privé. Aucun accès DNS ou IMAP réel,
aucune activation, aucune fusion. Pas encore d'authentification fiable
des messages, de registre d'événements ou de preuve de diffusion.


## Lot 4B — politique de provenance (simulation uniquement)

Références : RFC 8601 (https://www.rfc-editor.org/rfc/rfc8601.html),
documentation Infomaniak de sécurité des messages
(https://news.infomaniak.com/securite-et-delivrabilite-emails/).
La documentation consultée confirme les contrôles SPF/DKIM/DMARC,
mais ne suffit pas à établir une frontière de confiance exploitable
pour les en-têtes Authentication-Results reçus via IMAP.

`scripts/ondes_mail_provenance.py` est une politique d'évaluation,
pas un vérificateur SPF/DKIM/DMARC. Elle ignore les déclarations
Authentication-Results, Received-SPF ou ARC contenues dans le mail
comme sources d'autorité. Une attestation indépendante doit être
authentifiée par un vérificateur externe fourni par le processus de
confiance (jamais sélectionné par le mail). Elle doit être liée aux
octets exacts du message, à l'application, à une adresse From unique
et à une organisation identifiée non révoquée. La simulation impose
un contrôle DKIM réussi, couverture du corps et du champ From,
DMARC réussi, alignement exact des domaines et fraîcheur du contrôle
(24 h, tolérance future 5 min). SPF seul est insuffisant.
L'alignement souple et les cas de redirection restent à examiner.

Aucun émetteur ni vérificateur d'attestations réel n'est implémenté.
Les tests utilisent une signature HMAC fictive distincte pour
simuler l'authentification hors bande ; ce n'est pas le choix
cryptographique du déploiement. L'autorité réelle devra être isolée
du collecteur, vérifier la provenance au point de réception ou
effectuer une validation cryptographique indépendante avec une
bibliothèque éprouvée, et fournir un résultat authentifié.
La validation de la couverture DKIM et des résultats DNS/DMARC,
l'anti-rejeu durable, les rotations de clés, les vérifications
historiques et l'ancrage au registre de confiance restent à réaliser.
Même en cas de réussite simulée, senderAuthenticated, publicUseVerified
et publicationAllowed sont toujours faux. Aucun passage automatique
au niveau 2, aucune publication ni preuve événementielle accordée.

Neuf tests fictifs couvrent les en-têtes falsifiés, la liaison au
message et à l'application, la modification de l'attestation, la
fraîcheur, l'alignement, la couverture, la révocation et les erreurs.
Aucun DNS réel, aucune lecture de boîte, aucun accès secret, aucune
fusion. La durée de 24 h concerne l'attestation de vérification,
pas l'âge du communiqué ; les preuves durables historiques feront
l'objet d'un contrat séparé.


## Lot 4C — mémoire des reçus et révisions calendaires (simulation)

`scripts/ondes_mail_evidence.py` conserve localement, dans l'état SQLite
privé lié à l'application, une empreinte de message exact, une empreinte
d'organisation, une empreinte d'attestation et le dernier numéro de
révision ICS par couple organisation/UID. Les revendications substantielles
du calendrier (dont titre et lieu) sont liées à une empreinte HMAC,
sans restitution de texte. Seul un message ayant passé la politique
de provenance simulée et la chaîne MIME avec des calendriers explicites
peut être enregistré. Le registre d'identité est revérifié dans la
transaction, notamment en cas de révocation concurrente.

Le même message exact est un doublon ; une nouvelle transmission de
la même revendication au même numéro de version est distinguée d'une
révision supérieure. Un numéro inférieur ou un contenu substantiel
contradictoire au même numéro retient le message entier, sans écriture
partielle. Deux organisations peuvent utiliser le même UID sans être
confondues. Aucune révision supérieure ne vaut approbation d'un report,
d'une annulation ou d'une modification du catalogue.

Les tables ne contiennent ni mail brut, ni nom d'événement, ni lieu,
ni adresse d'expéditeur, ni dates de spectacle en clair. Les empreintes
pseudonymisées sont des données privées. Les tags d'intégrité vérifient
les lignes utilisées, pas la suppression ou la restauration complète de
la base. Cette étape n'est pas encore un registre complet des preuves
publiques : l'attestation réelle, le rapprochement avec les catalogues,
les révisions non ICS, la conservation de références publiques vérifiées,
les dates de rétention, l'ancrage externe et la purge restent à faire.
Les documents mixtes PDF/images sont retenus dans cette simulation.
Neuf tests fictifs ajoutés, sans réseau ni accès aux boîtes.
Aucune intégration aux Publishers ni activation de production.


## Lot 4D — cycle de vie local, réexamen et purge technique (simulation)

Le socle de collecte enregistre désormais les dates techniques des reçus
et observations dans la même transaction que le checkpoint. Les seules
observations de type attachment_review sont inscrites dans une file
locale de réexamen. Les restrictions explicites et messages en
quarantaine ne sont jamais libérés automatiquement par écoulement du
temps. Le module `scripts/ondes_mail_lifecycle.py` est une répétition
hors ligne avec source et lecteur de documents fictifs injectés ; il
refuse le connecteur IMAP réel et le lecteur natif par défaut.
Le réexamen utilise exclusivement une référence de reçu du UIDVALIDITY
courant déjà enregistré. Le contenu relu doit avoir exactement la même
empreinte ; après changement d'époque une nouvelle observation du même
message peut fournir un nouveau reçu. Aucun corps ou document copié
dans la file. Premier réexamen après 1 h, délais exponentiels et trois
tentatives maximum. Dix réexamens par passage. Une réussite ne donne
qu'un état private_review_only, ne modifie pas l'observation originale
et ne produit aucun candidat ou permission de publication. Les raisons
persistées sont des codes fixes. Les erreurs techniques sont retenues
ou différées ; les restrictions révélées par un document sont terminales.

Politique provisoire à valider avant pilote : après 30 jours, purge
logique locale des détails des observations, références de reçus et
lignes de réexamen, dans des transactions bornées à 200 observations
et 200 reçus par passage. Les empreintes HMAC de message deviennent
des tombstones afin de préserver la déduplication même après un
changement d'UIDVALIDITY. Le checkpoint et les époques restent intacts.
Les tables d'identité et de preuves ne sont pas modifiées. Les lignes
anciennes sans date de création explicite sont laissées en attente
d'une migration. SQLite secure_delete est activé ; cela ne garantit pas
la disparition des copies, sauvegardes, journaux historiques ou blocs
du support. La durée de conservation des tombstones et preuves, la
gestion de la capacité totale et des sauvegardes, la purge vérifiable
et la politique de réexamen des contenus confidentiels après preuve
indépendante restent à définir. Aucun original n'est supprimé ou
modifié sur le serveur de messagerie. Aucun accès réel, aucune
planification, aucune fusion. Neuf tests synthétiques supplémentaires.


## Lot 5A — passerelle de recherche Grosses Ondes (simulation)

`scripts/ondes_mail_go_bridge.py` rejoue la politique de provenance et
la chaîne MIME sur les mêmes octets. Il ne traite que les blocs textuels
explicites sans pièce jointe, et ne reçoit pas de candidats construits
à l'extérieur. Il utilise le vrai `music_common_name_index.NameIndex`,
avec ses entrées catalogue/historique/admissions internationales,
ses contrôles d'homonymes et de révocations. Les instantanés fournis
aux tests sont fictifs ; l'authentification des instantanés de production
reste obligatoire. Les identités reconnues ne deviennent jamais
des genres d'événement ou des preuves de programmation.

Concerts : rapprochement exact nom de salle + commune, adresse et code
postal s'ils sont présents ; comparaison en lecture seule du créneau
date/salle et du plateau local reconnu avec le catalogue. Une concordance
est un indice de doublon à confirmer, pas une décision de suppression.
Aucun GPS ni preuve d'identité du lieu accordé. Festivals : nom exact
(éventuellement suffixe année explicite retiré), commune et année ;
distinction édition antérieure, édition potentiellement existante,
ambiguïté et divergences de dates/programme. Une programmation partielle
ne remplace rien ; aucune programmation journalière ni lieu repris de
l'édition précédente. Ce rapprochement minimal ne remplace pas le
contrat actuel de qualification des éditions.

Le rapport ne contient que des compteurs et des statuts fixes.
Aucun identifiant de catalogue, URL, nom, adresse, événement, approval,
patch, ou candidat prêt à publier n'est restitué. Les modules actuels
exigeant une nouvelle lecture indépendante d'une page officielle
ne sont pas alimentés par de faux objets de preuve web.
La passerelle est un diagnostic d'intégration, pas encore un adaptateur
d'écriture au registre Concerts/Festivals. Un futur contrat privé de
piste mail devra porter les références minimisées, la preuve de diffusion
et le chemin de vérification indépendante, sans modifier les règles
existantes. Le raccordement ICS/PDF, la réconciliation inter-sources
et le traitement des changements restent à réaliser.
Neuf tests synthétiques ajoutés, aucun réseau ni écriture de registre
de production, aucun Publisher, aucune fusion ou planification.


## Lot 6A — passerelle de recherche P'tites Ondes (simulation)

`scripts/ondes_mail_bridge_common.py` mutualise la relecture du
message exact, le contrôle simulé de provenance, le garde MIME,
l'extraction des blocs et la revérification de non-révocation pour
GO et PO. Aucun message réel ni pièce jointe n'est traité par
ces passerelles. Les règles GO restent inchangées.

`scripts/ondes_mail_po_bridge.py` réutilise le véritable
`ptitesondes_family_activity_classification.propose_family_activity`,
y compris le veto sur l'activité principale. Les âges explicitement
annoncés sont des revendications, non des preuves d'audience.
Les activités musicales sont orientées vers leur circuit historique ;
seules les propositions de lecture et spectacle jeunesse reconnues
par le classificateur sont comptées dans les pistes non musicales.
Les exclusions et contradictions d'audience ne sont pas levées.
Les sorties passées sont écartées. La comparaison avec les sorties
existantes utilise le normalisateur PO, titre/commune/lieu,
date de début/fin et heure ; une séance ressemblante n'est jamais
supprimée, et une plage de dates ne crée pas de séances intermédiaires.

Les lieux permanents sont des pistes distinctes sans date ou horaire.
Rapprochement nom/commune avec vérification des catégories du catalogue
`ptitesondes_places.CATEGORIES` et détection de conflits d'adresse
lorsqu'elle est fournie. L'identité, l'accès public, la catégorie,
le GPS et la destination jeunesse doivent toujours être corroborés
par les preuves indépendantes déjà requises par le moteur.
Aucune catégorie n'est attribuée à un lieu nouveau sur la foi du mail.

Neuf tests avec messages et catalogues fictifs : lecture, spectacle,
musique, veto éditorial, âge, séances distinctes, lieux permanents,
provenance et séparation des applications. Le rapport est agrégé
et ne transmet aucun nom, adresse, événement ou données d'enfant.
Les entrées du futur pilote devront provenir d'instantanés authentifiés.
Aucun adaptateur d'écriture dans les dossiers privés n'est encore créé,
ni preuve d'usage public, ni vérification GPS ou de source officielle
réelle. Le chemin de remise minimisé, la qualification indépendante,
le traitement de prose libre et des documents et les tests de sécurité
de production restent nécessaires. Aucun scheduler ni publication,
aucune fusion autorisée.


## Lot 5B/6B — contrat commun de remise privée (simulation)

`scripts/ondes_mail_referrals.py` crée une file SQLite locale par
application, avec les routes concerts/festivals ou sorties/lieux.
Le contrat v1 de simulation conserve seulement des références UID/UIDVALIDITY,
des empreintes HMAC de message exact, d'organisation et de revendication,
la route, la création et l'expiration. Les champs libres, noms, lieux,
dates d'événements, liens, adresses et contenus originaux ne sont pas
recopiés. L'inscription rejoue le garde commun de provenance simulée
et l'analyse des blocs explicites, exige un reçu courant déjà collecté
et revérifie le registre dans la transaction. Aucun objet prétendument
approuvé ne peut être fourni directement à l'API.

Les revendications exactement identiques du même organisateur et de
la même route ne créent pas de deuxième référence. Une nouvelle
attestation conforme et un reçu courant peuvent renouveler une
référence devenue inaccessible après changement d'UIDVALIDITY.
Ce n'est pas une identité événementielle inter-sources : une variante
de texte ou un autre organisateur peut produire une piste distincte.
Les lignes ont un tag HMAC ; la suppression/restauration complète
de la base n'est pas couverte. L'audit agrégé exclut les références
expirées, indisponibles ou provenant d'organisations révoquées.
Le plafond provisoire est 10 000 lignes, 40 pistes par inscription ;
la purge explicite et bornée supprime les références expirées,
sans toucher aux originaux ni aux empreintes du collecteur.
La fenêtre de conservation ne dépasse pas celle du reçu/observation.

Cette file est une file de découverte à qualifier, pas une file
d'admissions. Le type annoncé ne prouve pas l'admissibilité éditoriale.
Les passerelles de simulation GO/PO restent des diagnostics distincts :
aucun consommateur du registre privé des moteurs, aucun transfert
de champs ni publication n'est raccordé. L'analyse de prose libre,
les formats documentaires, les preuves réelles d'usage public et
de provenance, l'authentification des instantanés, les contrôles
indépendants existants, la réconciliation inter-sources et la
sécurisation du stockage restent des prérequis. Les neuf tests
supplémentaires utilisent des données fictives, sans accès réseau
ni boîte réelle, sans fusion ou planification.


## Rapport d'activité et de qualité (simulation)

`scripts/ondes_mail_reporting.py` produit un instantané agrégé privé
par application, sans écriture ni réseau. Il réutilise le contrôle
d'intégrité et de disponibilité des références dans la même transaction
de lecture SQLite que les compteurs d'identité et de collecte.
Fenêtre de 7 jours par défaut, configurable de 1 à 30 jours :
reçus techniques conservés (y compris les doublons exacts lors des
rescans), nouvelles observations uniques, classifications initiales,
observations en attente de documents. Le stock courant de réexamen
et de références disponibles, expirées, indisponibles ou révoquées
est distingué des flux de la période. Les références sont ventilées
par moteur. Les reçus anciens sans date de conservation et tombstones
de déduplication restent signalés séparément. La période ne garantit
pas une couverture historique complète : la purge peut avoir retiré
les détails et un rescan peut compter de nouveau un reçu.
Les totaux de durée de vie ne sont pas reconstruits.

Le nombre d'organisations identifiées ne vaut pas nombre de sources
professionnelles authentifiées. Le nombre de documents réellement
analysés, les incidents de confidentialité confirmés et les résultats
des moteurs ne sont pas encore mesurables : ils sont représentés par
null et non par un zéro trompeur. En particulier, chaque route conserve
des champs distincts pour les événements admissibles exclusivement
découverts par mail, mises à jour admissibles, événements déjà au
catalogue, doublons inter-sources évités et publications. Aucun de
ces résultats n'est déduit des références en attente. Il faudra
des retours fiables des moteurs, un identifiant événementiel vérifié
et une attribution de découverte documentée pour renseigner ces KPI.

Le rapport consolidé maintient GO et PO séparés. Une application
indisponible ou en erreur est signalée comme telle sans effacer
les résultats de l'autre. Aucun identifiant, contenu de mail, nom,
adresse, URL, UID ou empreinte ne sort du rapport. Neuf tests
synthétiques vérifient les compteurs, les bornes temporelles,
la purge, la révocation, l'intégrité, le caractère lecture seule
et l'isolation. Pas de journal d'activité durable supplémentaire,
ni de planification, de transmission aux moteurs ou de publication.


## Répétition intégrée hors ligne

`scripts/ondes_mail_fixture_cycle.py` est une entrée explicite réservée
aux fixtures synthétiques sur un état SQLite privé jetable, initialisé
administrativement. Elle n'instancie aucun connecteur IMAP, ne connaît
aucun mot de passe, n'exécute pas de parser natif par défaut et ne contient
aucun scheduler. Le faux serveur est construit à partir d'un dictionnaire
borné en mémoire (2 000 messages, 32 Mio cumulés). Les signatures et
lecteurs de documents injectés dans les tests sont fictifs, jamais
des autorités de production. Le marqueur de fixture exige une
initialisation distincte ; il ne constitue pas un contrôle d'accès
de production.

Un cycle utilise le verrou local existant, vérifie l'état, collecte,
réexamine éventuellement les pièces jointes arrivées à échéance avec
lecteur simulé, rejoue les reçus conservés, puis produit le rapport.
Le checkpoint de qualification est distinct du curseur de collecte.
Au maximum dix reçus sont rejoués par cycle ; une erreur de provenance
ou une référence momentanément indisponible peut donner lieu à trois
tentatives bornées. L'empreinte du contenu relu est comparée au reçu.
Les restrictions et incohérences ne sont pas levées. Une erreur
d'intégrité ou de capacité interrompt la répétition au lieu de déclarer
le reçu traité. La file de références reçoit les blocs texte ; les
calendriers explicites alimentent uniquement la mémoire de révisions.
Les autres documents restent en revue privée sans remise nominative.
La réussite d'un cycle ne signifie pas que toutes les pistes sont
admissibles ni que les moteurs les ont consommées.

En cas d'arrêt après une transaction de remise mais avant le checkpoint
de replay, la répétition s'appuie sur la déduplication du registre de
références ou de preuves, sans recréer la même entrée. Les compteurs
par invocation peuvent être incomplets en cas d'interruption ; le
rapport d'état durable ne prétend pas restituer un flux exhaustif.
La progression de cette répétition est propre à une base de test
jetable ; sa rétention/intégrité et la coordination inter-hôtes devront
être redéfinies pour un véritable orchestrateur.

Neuf tests ajoutés pour le cycle, le redémarrage après remise,
la reprise différée, les références renouvelées, les limites,
le refus d'un faux contenu, le bootstrap et l'isolation GO/PO.
Les diagnostics éditoriaux des passerelles GO/PO restent des
composants séparés : ils ne constituent pas encore des consommateurs
de la file et le cycle ne transmet rien aux vrais registres.
Les authentifications, preuves de diffusion, qualification indépendante,
stockage persistant et isolation documentaire réels restent non validés.
Aucune activation, fusion ou connexion réelle.


## Consommateur privé des références (simulation en lecture seule)

`scripts/ondes_mail_referral_consumer.py` relie la file locale aux
diagnostics des passerelles GO/PO. Il ne fonctionne qu'avec le faux
serveur en mémoire de la répétition intégrée et les instantanés
fictifs fournis au test. Il vérifie la référence authentifiée, sa
disponibilité, son expiration et la non-révocation de l'organisation.
Il relit les octets exacts et rejoue la provenance simulée et le
garde commun. Le candidat doit être l'unique bloc dont l'empreinte
de revendication, l'organisation et la route correspondent.
Les autres blocs du même message ne sont pas transmis à cette route.

Les contrôles réutilisent les fonctions existantes des passerelles
et le vrai NameIndex GO ou le classificateur éditorial PO, sans
créer d'autre politique d'admission. La référence et le registre
sont revérifiés après le diagnostic ; un changement concurrent
invalide ce résultat. Seuls des compteurs agrégés sont retournés.
Les références restent en attente : aucun acquittement ni état
d'admission, aucune écriture dans les registres, aucun Publisher,
aucune preuve de diffusion ou de publication. Les pages sont
limitées à dix références par défaut avec offset, uniquement pour
une file fictive stable ; une modification entre pages peut déplacer
des lignes, et aucune couverture exhaustive n'est garantie.
Ce n'est pas encore le curseur durable de consommation en production.

Neuf tests synthétiques supplémentaires : liaison individuelle
des blocs d'un communiqué, séparation GO/PO, diagnostics éditoriaux,
pagination, référence corrompue, revendication absente malgré
un tag valide, modification des octets, révocation, expiration,
lecture seule et répétition sans acquittement. Les vrais contrats
de remise des preuves indépendantes et de retour des moteurs
restent à construire, de même que les cas documentaires.
Aucune activation, connexion réelle ni fusion.


## Préflight documentaire natif — garde avant le pilote

Les commandes Bubblewrap imposent désormais un espace utilisateur
explicite, l'interdiction des espaces utilisateur imbriqués,
la séparation réseau/PID/montages/IPC/UTS, la suppression des
capacités, un système racine en lecture seule et un tmpfs /tmp
de 32 Mio. Référence des options :
https://github.com/containers/bubblewrap/blob/main/bwrap.xml.
Le worker compare les six espaces de noms aux identifiants du
lanceur, refuse les capacités effectives/permitted/ambient, exige
NoNewPrivs, vérifie les montages en lecture seule, la taille et
l'écriture du tmpfs, l'absence des chemins sensibles sélectionnés,
la liste d'environnement et la seule interface loopback. Ce
contrôle s'applique avant chaque analyse native, pas uniquement
au préflight. Aucun repli hors isolation. Il ne prouve pas
l'absence d'une faille du noyau ou des bibliothèques. Le runtime
doit être dédié, sans secrets dans les chemins montés (notamment
/usr), avec Bubblewrap non setuid compatible et dépendances
système contrôlées. Les limites de processus/cgroup, la politique
syscall et la disparition des descendants après timeout restent
à éprouver sur l'infrastructure cible.

PDF : rejet avant extraction si nombre de pages hors 1..6,
chiffrement, JavaScript détecté, formulaire interactif ou pièce
jointe intégrée signalée par pdfdetach. Champs absents/ambigus
ou commande indisponible = refus. Ces indicateurs ne constituent
pas un assainisseur exhaustif de PDF (autres actions, couches
invisibles et contenus non restitués possibles). Aucun droit de
diffusion déduit du texte extrait.

Préflight explicite sur un environnement Linux de test propre :

    python3 -m scripts.ondes_mail_document_preflight

Dépendances : /usr/bin/bwrap, /usr/bin/python3 avec Pillow,
Poppler (pdfinfo, pdfdetach, pdftotext), Tesseract avec fra+eng,
police DejaVu Sans Bold pour les fixtures. Aucun téléchargement,
installation ou accès réseau n'est effectué par ce préflight.
Il vérifie le même lanceur et le même worker via un jeton fixe,
puis teste neuf cas natifs avec documents synthétiques générés
en mémoire : PDF texte, limite de pages, JavaScript vide à
refuser, PDF invalide, OCR PNG/JPEG/WebP, limite raster et PNG
invalide. Le seul résultat est un rapport booléen fixe, sans
texte extrait ; code de sortie non nul en cas de blocage. Sans
isolation effective, les neuf cas natifs ne sont pas exécutés.
Le préflight est nécessaire, mais insuffisant pour certifier
une production. Cinq nouveaux tests unitaires simulés vérifient
le contrat des gardes et les fixtures. Aucun workflow de
production, installation ou scheduler modifié.


## Vérification cryptographique DKIM indépendante — profil de fixture

`scripts/ondes_mail_dkim.py` introduit un appel au véritable
vérificateur DKIM de dkimpy 1.1.8 (https://pypi.org/project/dkimpy/1.1.8/).
Références : RFC 6376 et RFC 8301. Pas de cryptographie DKIM maison,
aucune substitution si la bibliothèque manque, aucune installation
automatique. La version est un choix provisoire à revoir avec
l'audit des dépendances, leurs empreintes et le runtime cible.
La distribution source publiée sur PyPI n'a pas d'attestation
de provenance de publication ; sa seule présence sur PyPI n'est
pas une validation de sécurité.

Le profil initial est volontairement étroit : une signature unique,
transport CRLF sans ambiguïté, RSA-SHA256, clé d'au moins 2048 bits
(minkey transmis à dkimpy), domaine d= exactement aligné sur le
From unique, sélecteur DNS borné, corps simple entièrement signé
sans l=, en-têtes essentiels signés et non dupliqués, contrôle des
tags de clé. Le corps est vérifié sous canonicalisation DKIM, pas
octet par octet (les lignes vides finales peuvent notamment être
neutralisées). Les signatures multiples, corps relaxed et clés
hors profil sont retenus, même s'ils peuvent être légitimes.
Les déclarations Authentication-Results ne sont pas une preuve.
La bibliothèque reçoit les octets originaux et un seul callback
de résolution DNS explicitement limité à une clé TXT fictive
du domaine .invalid ; aucun DNS réel ni requête réseau. Une
signature de domaine valide ne prouve pas l'usage de la boîte
mail exacte ni la vérité de l'annonce. Ne fabrique aucun résultat
SPF/DMARC, aucune attestation de provenance de production.
Même le succès cryptographique de fixture laisse
senderAuthenticated, publicUseVerified et publicationAllowed faux.

Préflight autonome, explicitement sur un environnement de test :

    python3 -m scripts.ondes_mail_dkim_preflight

Nécessite dkimpy 1.1.8 et /usr/bin/openssl. Il génère deux clés
RSA éphémères en mémoire, signe un message synthétique et
vérifie la signature, les modifications du corps et du sujet,
l'ajout de texte, l'en-tête MIME non signé, le paramètre l=,
la mauvaise clé, les en-têtes d'authentification forgés et le
profil de canonicalisation refusé. Seuls des booléens sont
affichés. Aucune clé privée committée ou écrite par le code,
aucun message réel. Dépendance absente : rapport bloqué et
code de sortie non nul avant les essais cryptographiques.
Neuf tests unitaires simulent les interactions avec dkimpy ;
ils ne remplacent pas le préflight cryptographique effectif.

Restent à réaliser : validation native de la bibliothèque,
résolution DNS contrôlée et authentifiée selon une politique
définie (DNS historique, rotations, révocations, erreurs et
limites), support prudent des signatures courantes hors profil,
vérification DMARC indépendante et éventuelles preuves SPF
fiables issues du point de réception. L'attestation de provenance
simulée existante n'est pas alimentée par ce module. Il ne fait
partie d'aucun cycle de production ou workflow de publication.
Aucune activation, fusion ni connexion réelle.


## Contrat DNS et DMARC — répétition hors ligne

`scripts/ondes_mail_dns_dmarc.py` introduit un contrat borné pour
des réponses DNS TXT fictives. Références : RFC 9989 (mai 2026,
https://www.rfc-editor.org/rfc/rfc9989.html), RFC 4035
(https://www.rfc-editor.org/rfc/rfc4035.html). La RFC 9989
remplace le cadre RFC 7489 ; cette première répétition n'est pas
une implémentation DMARC complète ni un validateur DNSSEC.

Un instantané doit être authentifié intégralement par un vérificateur
de fixture distinct, lié à l'application, aux octets du message et à
l'heure de capture. Deux noms TXT exacts seulement : le sélecteur DKIM
dérivé de la signature et _dmarc du domaine From. Les fragments TXT
d'un même enregistrement sont concaténés dans l'ordre, les
enregistrements restent distincts. Limites de nombre et de taille,
TTL positif, fraîcheur plafonnée à une heure, pas de capture future.
Pas de réseau, pas de résolveur externe ni de preuve DNSSEC réelle.
Le statut secure d'une fixture ne prouve rien en dehors de ce test.
Le futur résolveur devra assurer sa validation DNSSEC ou utiliser
un validateur de confiance via un canal authentifié ; le bit AD seul
n'est pas une preuve suffisante. Les statuts insecure, bogus,
indeterminate, absence de clé, absence de politique, réponses
multiples ambiguës ou erreurs temporaires sont retenus. Les CNAME,
résolutions indirectes, domaines non signés et TTL nuls restent
hors de ce profil conservateur.

Le contrôle DMARC exige une politique directe unique, un tag p
explicite valide, et recalcule la vérification DKIM avec la clé
exacte du même instantané. Le résultat p=none/quarantine/reject
est une préférence de traitement des échecs, pas une preuve
d'authenticité ; aucune règle de livraison n'est appliquée.
Aucun Tree Walk, héritage, alignement relâché, voie SPF, rapport
DMARC ou envoi de mail. Les politiques valides hors profil sont
retenues. La clé révoquée est refusée par le garde DKIM existant.
Même un succès de fixture laisse dmarcVerified, spfVerified,
senderAuthenticated, publicUseVerified et publicationAllowed faux.

Neuf tests avec instantanés synthétiques et appel cryptographique
mocké vérifient liaison, authentification de la fixture, TTL,
statuts négatifs, ambiguïtés, fragments TXT, politique et
recalcul du contrôle DKIM. La validation cryptographique native,
la source DNS authentifiée, la rotation des clés et les limites
des preuves historiques, la compatibilité des domaines légitimes
sans DNSSEC, la politique complète RFC 9989 et la preuve de
réception SPF demeurent des travaux distincts. Aucun raccordement
à l'attestation de provenance réelle, aucune lecture de boîte,
aucune activation ou fusion.


## Qualification de l'hôte et du stockage avant pilote

Architecture proposée, non déployée : un hôte Linux dédié ou une
machine virtuelle existante autorisée, avec deux identités système
non privilégiées distinctes et un stockage local persistant par
application. Deux répertoires privés de mode 0700, bases SQLite
et verrous de mode 0600, clés HMAC distinctes, mots de passe
d'application distincts, lecture IMAPS seule. L'isolation des
identités doit être réellement vérifiée ; deux bases sous le
même UID ne suffisent pas. Aucun état de messagerie dans Git,
les caches/artifacts publics de CI ou le répertoire web.
Aucune souscription, création de serveur, installation de
service ou configuration de production à ce stade.

`scripts/ondes_mail_host_preflight.py` est une commande explicite
pour un répertoire de test jetable existant et privé :

    python3 -m scripts.ondes_mail_host_preflight --scratch-root /chemin/fixture-prive
    python3 -m scripts.ondes_mail_host_preflight --scratch-root /chemin/fixture-prive --native

Le chemin doit être absolu, possédé par l'identité courante, sans
composants symlinks et inaccessible aux autres utilisateurs.
Le programme crée uniquement un sous-répertoire temporaire,
avec deux bases et des clés de test éphémères. Il n'ouvre
aucune base existante. Il vérifie l'espace libre (profil initial
256 Mio minimum), le type de montage (ext4/xfs/btrfs retenus
pour le profil initial, overlay/tmpfs/NFS ou inconnu non validés),
les modes privés et la liaison compte/clé, l'exclusion entre
processus et la libération du verrou. Un processus enfant écrit
une transaction synthétique avec un journal de rollback réel,
puis quitte brutalement sans commit ; réouverture, rollback,
integrity_check et fsync du répertoire sont vérifiés.
Le répertoire jetable est supprimé en sortie normale. Cela
ne démontre pas la persistance après redémarrage de l'hôte,
une panne électrique, une restauration de sauvegarde ou
l'absence de fuite dans des snapshots du système.

Le rapport recense les binaires système, Pillow dans
/usr/bin/python3, la version dkimpy retenue, les langues OCR
et la police de fixture. Les préflights document et DKIM ne
sont lancés qu'avec --native et les dépendances requises.
Aucune installation ou résolution DNS externe. Aucun chemin
privé, contenu, identifiant, clé ou exception dans le rapport.
Le statut local_checks_passed ne donne aucune autorisation :
productionReady, realMailAuthorized, trustedDnsVerified,
rebootPersistenceVerified, separateServiceIdentitiesVerified
et backupRestoreVerified restent faux. Sept tests ajoutés,
incluant de vrais processus et des bases jetables.

Conditions supplémentaires avant toute demande de pilote :
choix et autorisation explicite de l'hôte et de son coût,
audit de l'image et dépendances (versions/empreintes et correctifs),
préflights natifs réussis, deux identités système distinctes et
tests de non-accès croisé, disque persistant et essai de
redémarrage/restauration chiffrée, quotas et rétention des
sauvegardes, gestion des secrets hors dépôt et rotation/révocation,
source DNS et attestation de réception de confiance, accès
IMAPS borné et TLS vérifié, preuve de diffusion publique,
consommateurs et retours fiables des moteurs. Aucun secret ne
doit être demandé dans la conversation. Le pilote réel demeure
interdit sans accord explicite et ne sera pas un workflow de
publication. Les limites de stockage et la liste des types de
montage sont des hypothèses techniques provisoires.


## Retours durables de diagnostic — simulation seulement

`scripts/ondes_mail_fixture_feedback.py` enregistre une disposition
de diagnostic par référence dans la base de fixture explicitement
initialisée. Il reprend le consommateur individuel : relecture des
octets, contrôle d'empreinte, provenance simulée, sélection du bloc
exact, réutilisation des diagnostics GO/PO. Les dispositions sont
past, editorial_held, potential_existing, identity_review et
research_needed. Elles ne constituent ni une admission, ni un
doublon confirmé, ni une publication. Aucune décision externe
de moteur n'est acceptée par evaluate.

Le résultat est lié au HMAC de la référence, à son identifiant,
au moteur et à une empreinte des données de l'instantané fictif
et de la date éditoriale. Cette empreinte ne certifie pas la
provenance de l'instantané, ni le code ou la fonction de
qualification. Un résultat identique est idempotent ; un autre
instantané ou résultat peut remplacer le diagnostic précédent.
Le stockage conserve seulement des codes, empreintes et dates
techniques, sans contenu de mail ou données événementielles
nominatives. La transaction revérifie l'identité de
l'organisation et la disponibilité de la référence avant
écriture. La validité du tag HMAC ne protège pas contre
la restauration complète de la base ni un hôte compromis.

Le rapport d'activité expose un stock séparé fixtureDiagnostics :
les diagnostics liés à une référence modifiée, révoquée,
expirée ou indisponible sont exclus des compteurs actifs.
L'instantané éditorial peut être obsolète ; aucune fraîcheur
n'est certifiée. Purge explicite des diagnostics expirés
(200 par passage), sans acquittement ni suppression de la
référence. Plafond de 10 000 lignes par application. Pagination
fictive du consommateur, pas encore curseur durable de moteur.
Les KPI de nouveaux événements admissibles exclusivement
découverts par mail, mises à jour, doublons inter-sources et
publications restent null. Pour mesurer ces résultats il
faudra les vrais contrats de qualification et d'identité,
les preuves de diffusion, les instantanés authentifiés et les
retours des moteurs de production. Neuf tests synthétiques
ajoutés. Aucun vrai registre de moteur écrit, aucune
publication, connexion réelle, activation ou fusion.


## Extraction des annonces en phrases explicites — premier profil français

Le correctif du registre de diagnostics transmet désormais l'identifiant
de ligne à la validation HMAC lors de la purge. Le test de corruption
attend le refus de tout le préflight avant sélection des pistes, sans
écrasement de la ligne altérée. La CI 48127878892 avait signalé ces
deux échecs ; une nouvelle validation est nécessaire.

`scripts/ondes_mail_announcement_sentences.py` reconnaît trois
familles étroites de phrases françaises entièrement délimitées :
concert avec artistes entre guillemets français, jour explicite
(année obligatoire), heure éventuellement annoncée et salle/commune ;
festival avec nom, deux dates complètes et lieu/commune ; spectacle
ou conte jeunesse avec titre, date, lieu/commune et âge éventuellement
explicite. Exemples fictifs dans les tests. Aucune adresse, heure,
programmation, tranche d'âge ou autre champ absent n'est inventé.
Le classificateur éditorial aval reste nécessaire, notamment si un
titre jeunesse ne suffit pas à établir l'activité principale.

Une phrase par paragraphe, maximum 40 paragraphes et 500 caractères
par phrase. Un paragraphe non reconnu empêche la remise de tous les
blocs ; les annonces ordinaires hors profil restent des indices de
recherche, pas des événements nominatifs. Aucune résolution des dates
relatives, héritage de champs, grille de tournée, résumé automatique,
interprétation d'un programme journalier ou extraction d'un lieu
permanent en prose. Les restrictions de diffusion, risques de données
personnelles, changements non vérifiés et champs ambigus restent
retenus. Le parseur de phrases n'est appelé que pour un corps texte
unique et sans pièce jointe. Les autres MIME ne bénéficient pas de
ce nouveau chemin.

Le résultat transitoire utilise le contrat de blocs existant. Un
dispatcheur commun au pipeline MIME et au garde de provenance
rejoue la même extraction ; il n'accepte pas un candidat fourni
directement par le mail. Le rapport MIME ne contient que le nombre
de candidats. La file privée conserve les mêmes références et HMAC,
jamais le texte ou les noms. Neuf tests synthétiques ajoutés, dont
un cycle complet hors ligne. Ce profil est un élargissement ciblé
de la syntaxe, pas une compréhension générale de communiqués.
Aucune activation, connexion réelle, dépense ou fusion.


## Tournées explicites — tableau texte à portée commune déclarée

`scripts/ondes_mail_tour_tables.py` reconnaît uniquement un tableau
annonçant expressément les artistes communs à toutes les dates.
Première ligne : Tournée — Artistes communs à toutes les dates :
« noms séparés selon le contrat existant ». En-têtes obligatoires
Date | Salle | Ville, suivis éventuellement des colonnes Heure,
Invités, Tarif dans cet ordre. Chaque ligne doit préciser une date
complète (année comprise), une salle et une commune. Une cellule
facultative vide signifie information non renseignée, pas reprise de
la ligne précédente. Les invités sont propres à la ligne ; aucun
artiste n'est propagé sans déclaration explicite de portée commune.

Le profil initial admet 2 à 20 lignes, sans adresse ou géographie
déduite, ni URL ou contact. Les doublons strictement identiques sont
dédupliqués. Plusieurs lignes divergentes à date/salle/commune
identiques sont retenues intégralement, même si deux séances
distinctes pourraient être légitimes. Une ligne invalide, une
restriction, une date relative ou une structure ambiguë empêche
la remise du tableau entier. Ce format strict ne couvre pas toutes
les affiches ou annonces de tournée réelles, ni les tableaux HTML,
PDF/OCR, les années implicites, ou les tournées PO.
Pas de programme journalier de festival à ce stade.

Le répartiteur commun MIME/provenance reconnaît ce format uniquement
dans un corps texte unique sans pièce jointe. Il utilise les mêmes
blocs transitoires, contrôles et références HMAC que les autres
annonces. Chaque concert donne une référence indépendante ; ni
adresse ni identité publique n'est vérifiée par l'extraction.
Neuf tests synthétiques ajoutés, dont le cycle intégré et son
rejeu sans duplication. Dernière base intégralement validée :
CI 48130154839, 4227 tests, 3 ignorés, 0 échec et 20 contrôles GPS.
Aucune activation, connexion réelle, dépense ou fusion.


## Programmations journalières de festival — profil texte explicite

Une annonce « Programmation journalière du festival : partielle »,
« complète » ou « nouvelles annonces » précise le nom du festival,
les deux dates complètes, la salle et la commune. Une programmation
 générale facultative précède le tableau Date | Artistes. Une seule
piste festival conserve une liste journalière transitoire distincte :
aucune propagation de la liste générale, aucune création de concert.
Chaque date de passage doit être explicitement située dans l’édition.
La déclaration complète exige une ligne pour chaque jour calendaire ;
les festivals non consécutifs restent hors de ce profil complet.
Maximum 18 lignes, année obligatoire, doublons identiques réduits,
conflits de ligne et restrictions retenus sans remise partielle.
Les annonces partielles ou additions ne retirent jamais un artiste.
Le pont compare en lecture seule lineupByDate de la même édition :
accord, sous-ensemble, date non documentée, ajout ou conflit si une
liste complète omet des noms connus. Aucun rapprochement entre éditions,
aucune correction automatique ni preuve de publication. Les diagnostics
nouveaux ou partiels sont à revoir ; le rapport ne contient que des
compteurs. Le même répartiteur MIME/provenance limite ce profil à un
corps texte unique sans pièce jointe. Dix tests synthétiques ajoutés.
Aucun HTML, OCR, horaires de passage, scènes multiples, activation,
connexion réelle, dépense ou fusion. Validation CI à obtenir.


## Tableaux HTML explicites — premier profil sans navigateur

Le collecteur reconnaît un unique tableau HTML dans un corps MIME unique
text/html sans pièce jointe, avec en-têtes th et cellules td explicites.
Une légende Concerts, Festivals, Sorties, Sorties jeunesse ou Lieux
permanents définit le type, ou une colonne Type explicite sans légende.
Les colonnes sont associées par libellé et peuvent changer d'ordre ;
les alias existants restent admis, pas les doublons d'alias. Les formats
tournée et programmation journalière réutilisent leurs règles existantes
via la légende du tableau (BR explicites pour les métadonnées journalières).
Aucune cellule vide n'hérite de la valeur précédente. Une ligne invalide
ou un conflit de créneau retient le tableau entier. Plafond de 20 lignes
de données et 18 colonnes, avec les limites plus strictes des profils
spécialisés.

Ce profil ne rend pas le HTML : aucune requête, navigateur, CSS, image,
lien ou code actif. Seuls quelques conteneurs et balises de mise en forme
sans attribut sont admis, avec scope=col sur th. Attributs de visibilité,
rowspan/colspan, tableaux imbriqués ou multiples, commentaires, balises
non closes, texte hors tableau et mise en page complexe sont retenus.
Les entités sont décodées et les restrictions et contacts recherchés
aussi dans les cellules décodées. Les alternatives MIME ne sont pas
fusionnées et le HTML multipart ne donne pas de piste nominative dans ce
profil. Les newsletters ordinaires complexes restent hors profil.

Le même répartiteur de feuille MIME est utilisé par le rapport et par
la relecture liée à la provenance ; le motif historique plain_block_required
reste stable pour les formats hors profil. Onze tests synthétiques ajoutés,
dont le cycle privé et son rejeu. Aucun nom ni texte dans les rapports,
aucun accès réel, activation, dépense ou fusion. CI à valider.


## Recherche structurée dans le texte PDF — agrégats uniquement

Un PDF textuel d'une seule page peut contenir des blocs Type explicites,
une tournée ou une programmation journalière déjà couverts par les
profils conservateurs. La sortie du lecteur isolé reste non fiable ;
le nouveau module ondes_mail_pdf_research ne recolle ni pages, ni
lignes, ni colonnes visuelles, ni corps et pièce jointe. Il refuse
les séparateurs de page internes pour un profil reconnu, les caractères
de contrôle/invisibles, les contacts, les restrictions, les conflits
de créneau et les champs incomplets. La sortie OCR d'une image ne passe
jamais par ce module. Les PDF sans profil reconnu restent des indices.

La lecture documentaire appelle le lecteur une seule fois et retourne
uniquement un compteur structuredResearchCount, sans aucun champ
nominatif. Le pipeline MIME expose documentStructuredCandidates dans
un compteur séparé de structuredCandidates, uniquement lorsqu'il y a
une seule pièce jointe PDF. Une erreur ou restriction ultérieure retient
l'ensemble et efface les compteurs. Aucun candidat documentaire n'est
encore transmis à la file nominative privée ; le cycle de fixture garde
documentReviewOnly. Ni certification native ni preuve de mise en page
visuelle, d'identité ou de diffusion. Onze tests synthétiques ajoutés,
incluant un cycle de revue sans nouvelle référence. La CI doit confirmer
la révision. Aucun accès réel, activation, dépense ou fusion.


## Géométrie OCR — revue privée, sans association extrapolée

Le worker isolé conserve les mots TSV du moteur d’affiches existant,
leurs boîtes et confiances et les dimensions de l’image normalisée
dans une enveloppe JSON versionnée et bornée. Aucun cache OCR partagé,
aucun téléchargement ni second moteur. Le parent vérifie le schéma,
les types, la confiance (minimum 60), la taille, les coordonnées
strictement dans l’image et les boîtes dupliquées. Les chevauchements
ambigus sont retenus ; chaque mot d’une ligne doit avoir un recouvrement
vertical d’au moins la moitié de la plus grande hauteur avec les autres.
Les espacements de plus de deux hauteurs minimales séparent des segments.
Ces seuils sont provisoires et ne certifient pas la structure visuelle.

Une association de revue GO exige sur un seul segment contigu la forme
explicite Date : date complète | Artistes : noms, avec confiance
minimale 85 pour tous les mots. Aucun rapprochement entre colonnes,
lignes, pièces jointes ou avec la programmation générale. Le compteur
ocrExplicitPairReviewCount n’est ni une piste événementielle structurée
ni une référence durable. Les dates et heures OCR générales sont
cherchées par segment, jamais par assemblage de colonnes. Les deux
ordres de texte sont contrôlés pour restrictions et contacts ; les
rapports ne gardent aucune boîte, nom, texte ou paire nominative.
Le compteur MIME est limité à une pièce jointe image unique et annulé
en cas de restriction. Les anciennes chaînes OCR injectées restent
compatibles pour les fixtures uniquement.

Dix tests synthétiques ajoutés, dont le contrat JSON du worker simulé.
Les affiches non explicitement structurées, dates implicites, scènes,
logos, colonnes graphiques et ambiguïtés de lecture ne donnent pas
de paire. Aucune certification native, preuve d’identité, transmission
nominative, activation, connexion réelle, dépense ou fusion.


## Passerelle PDF privée — prévisualisation de qualification

Le correctif du test OCR remplace Pillow par un module de fixture
et vérifie les appels du worker, sans installation ni changement de
l'isolation native. La CI 48151156031 comptait 4278 tests, une erreur
d'import Pillow et trois ignorés. Une nouvelle CI est nécessaire.

ondes_mail_pdf_bridge.preview est un point d'entrée explicite,
strictement réservé au type FixtureSource, à une base de répétition
initialisée et à un lecteur injecté de fixture (jamais le lecteur natif).
La référence doit appartenir à l'UIDVALIDITY courant, être retenue,
avoir un reçu et une observation non expirés et une revue documentaire
private_review_only achevée. Les octets exacts sont vérifiés par HMAC,
puis une attestation simulée de provenance complète est exigée avant
la lecture. Un seul PDF, aucun autre document, au plus un corps texte
simple ; aucune piste structurée du corps en parallèle. Le pipeline
MIME entier est vérifié avec une seule lecture liée aux octets de la
pièce jointe. Les champs sont reparsés depuis la même sortie transitoire.

Une identité de répétition de piste lie le HMAC du message, du PDF,
de l'organisation, de la route et de la revendication ; aucun de ces
identifiants n'est exporté ou écrit. Les diagnostics réutilisent
exactement les comparateurs GO/PO existants. Une revendication
identique déjà stockée par la file de corps de mail est un indice,
pas un doublon inter-sources confirmé. Le registre d'organisation
et le reçu/revue sont revérifiés dans une transaction de lecture avant
de retourner les agrégats. Toute révocation, altération ou expiration
retient le résultat. Les sorties de fixture ne démontrent ni la
fidélité visuelle du PDF ni la certification du lecteur.

Dix tests synthétiques ajoutés. Cette prévisualisation ne crée aucune
référence durable documentaire et ne modifie pas le cycle automatique :
le prochain contrat devra lier durablement la version du lecteur,
la sortie extraite et le reçu, gérer le rejeu et l'expiration sans
élargir les permissions de la file de corps de mail. Aucun accès
réel, publication, dépense, activation ou fusion.


## File documentaire durable — répétition explicite

Le correctif OCR utilise MagicMock pour le gestionnaire de contexte
Pillow simulé (CI 48158328992 : 4288 tests, une erreur de fixture,
trois ignorés ; les dix tests PDF ont réussi).

ondes_mail_pdf_queue.initialize et enqueue restent des commandes
de fixture explicites ; aucun changement du cycle automatique.
Une table séparée fixture_pdf_batches conserve un lot par empreinte
de message, lié à l'application, à l'organisation et à un reçu
documentaire revu. Seuls HMAC de message, PDF, extraction exacte,
revendications et métadonnées techniques sont conservés. Le profil
du lecteur est une constante de contrat de fixture, pas une preuve
de version binaire ou de fidélité de la lecture native. Aucun texte,
nom, date événementielle ou pièce jointe dans le lot.

Insertion atomique après nouvelle vérification de la provenance,
du reçu et de la revue. Rejeu exact idempotent ; tout changement
de sortie même sans changement des champs entraîne un conflit.
Un lot indisponible peut être rattaché à un reçu courant seulement
pour la même extraction et organisation. Les lots sont bornés à
10 000, les revendications à 40 par lot et la durée aux 30 jours
de rétention du reçu le plus ancien lié. Le rapport expose
fixturePDFQueue séparément de referrals, sans les additionner :
une même revendication peut exister dans les deux files.
Les lots expirés, révoqués ou indisponibles ne comptent pas dans
les pistes actives. Purge explicite et bornée, sans effacer les
mails. Un HMAC ne prouve pas l'absence de rollback de la base.

Dix tests synthétiques ajoutés. Pas encore de consommateur
individuel de lot PDF ni de preuve d'extraction signée indépendante,
pas d'intégration au cycle, pas de certification native, activation,
connexion réelle, dépense ou fusion. CI nécessaire.


## Consommateur individuel des lots PDF — simulation en lecture seule

Les CI 48160659430 et 48160930558 sont réussies. Le nouveau module
ondes_mail_pdf_consumer.preview sélectionne une route explicite par
appel, avec cinq lots maximum par page, sans curseur durable.
Les lots sans revendication de la route, expirés, révoqués ou
indisponibles sont écartés avant lecture. Le reçu courant et le HMAC
des octets du message sont vérifiés avant une nouvelle attestation
simulée. Une seule lecture du PDF par lot sélectionné ; comparaison
de l'empreinte du PDF, du profil et de la sortie exacte, puis de
l'ensemble des revendications, y compris celles des autres routes.
Seules les revendications de la route choisie entrent dans le
comparateur existant. Le reçu, le lot et l'organisateur sont revérifiés
avant d'exposer les agrégats ; une erreur de liaison retient toutes les
pistes de cette route dans le lot. Aucun acquittement ni mutation.
Pagination par lots sur fixture stable, sans garantie de couverture
si les lots changent entre pages. Les diagnostics ne sont pas des
résultats d'admission. Onze tests synthétiques ajoutés. Pas encore
de retour durable par piste PDF ni d'intégration automatique, pas de
certification native ou d'attestation d'extraction indépendante.


## Diagnostics documentaires durables — fixture uniquement

CI 48179225650 réussie. ondes_mail_pdf_feedback.evaluate réutilise
la sélection par route et la relecture exacte du consommateur PDF.
Chaque revendication produit une disposition du classificateur
existant ; potential_enrichment est réservé à une édition existante
avec nouvelle date ou ajouts journaliers explicites, sans conflit
ni signal de changement global ou de programmation partielle.
Aucune admission ni preuve d'enrichissement réel.

La table séparée fixture_pdf_feedback lie le HMAC du lot, de sa
version (tag), de la piste, de la route, et l'empreinte des données
de comparaison et du jour de référence. Une seule disposition
par piste et lot, révisable, sans texte ni champ événementiel.
Les résultats sont recalculés, jamais fournis par un appelant externe.
Tous les diagnostics d'une route dans un lot sont écrits atomiquement
après revérification du reçu, du lot, de l'organisateur et des données
de comparaison. Rejeu idempotent, capacité 10 000 lignes, expiration
alignée sur le lot. Un changement de version invalide le diagnostic
précédent jusqu'à nouvelle qualification. Purge bornée indépendante.

Le rapport fixturePDFDiagnostics expose les dispositions encore
liées à des références disponibles et distingue les diagnostics
obsolètes ou indisponibles. Ni fraîcheur des données de catalogue
ni code du callback genre ne sont attestés par le HMAC de snapshot.
Les compteurs de production restent non mesurés. Onze tests ajoutés,
CI requise. Aucun changement du cycle automatique, aucune activation,
aucune connexion réelle, dépense ou fusion.


## Cycle PDF opt-in — répétition de bout en bout

CI 48181476505 réussie. Initialiser explicitement la file, les
diagnostics et la progression avec ondes_mail_pdf_cycle.initialize
sur un état de fixture déjà initialisé. Les paramètres optionnels
pdf_snapshots et pdf_today de fixture_cycle.run activent la seule
étape documentaire de simulation, avec lecteur injecté obligatoire.
Sans ces paramètres, le comportement historique reste inchangé.
Le verrou de cycle existant couvre les nouvelles étapes.

Après collecte, revue et replay historique, un balayage indépendant
de cinq reçus revus maximum par invocation reprend aussi les anciens
documentReviewOnly ; le dernier UID par empreinte dans l'epoch
courant est sélectionné. Les PDF uniques seulement sont proposés à
la file, avec vérification exacte du message et provenance simulée.
Les autres pièces restent en revue privée. Les motifs de refus
attendus sont comptés et revisités lors d'un balayage suivant ;
les erreurs d'intégrité/capacité non reconnues arrêtent l'étape.
Chaque route qualifie au plus une page de cinq lots par invocation.
Les compteurs de chaque étape sont séparés du stock durable.

Une ligne HMAC de progression par compte conserve l'epoch, le dernier
UID et les offsets par route ; remise à zéro lors d'un changement
d'epoch et parcours rotatif. Le checkpoint n'est enregistré qu'après
les transactions en aval. Une interruption rejoue donc les étapes
déjà commises, sans dupliquer les entrées. La pagination n'est pas
un instantané stable : aucune garantie de couverture entre pages si
la file évolue, et les sweeps suivants réexaminent les pistes.
La revue initiale ne constitue pas une attestation indépendante de
l'extraction. Dix tests synthétiques ajoutés, CI requise. Aucun
scheduler, pilote réel, certification native, activation ou fusion.


## Préflight natif documentaire v2

CI 48188599121 : 4 330 tests généraux (3 ignorés), 298 tests
spécifiques mail réussis ; puis 20 tests complémentaires réussis.
Le worker exige maintenant que le nombre de séparateurs de pages
Poppler corresponde exactement au nombre annoncé par pdfinfo,
avec séparateur final obligatoire. Aucun assemblage de pages pour
la recherche structurée.

Le préflight natif v2 ajoute cinq cas : restitution exacte et
répétable de blocs concert GO et sortie PO, refus des blocs
multipages, embargo et validation de la géométrie OCR réelle.
Le rapport ne contient que des booléens ; un échec bloque le
préflight. Cinq tests unitaires nouveaux vérifient le contrat,
pas les exécutables natifs. Le préflight hôte utilise déjà ce module.

Exécuter sur l'hôte Linux dédié, sans secrets, sous l'identité
de service non-root, après mise à disposition indépendante des
dépendances système (Bubblewrap, Poppler, Tesseract fra+eng,
Pillow système, police de fixture) :
    python3 -m scripts.ondes_mail_document_preflight
Aucun installateur ni workflow de déploiement ajouté. Le test
natif n'a pas été exécuté ici : Bubblewrap et Pillow système
absents de l'environnement disponible. Pas de fallback hôte.
Un succès sur fixtures n'établit ni sécurité exhaustive du
parseur, ni fidélité visuelle des PDF, ni certification de l'hôte,
ni permission de connecter un compte ou publier.


## Porte de confiance combinée — simulation

CI 48192552428 réussie. ondes_mail_auth_chain.evaluate exige une
attestation de reçu externe et un instantané DNS de fixture signé,
liés au même message et compte ; vérifie le reçu et l'identité avant
la vérification cryptographique DKIM sur le TXT exact, puis revérifie
le registre après ce contrôle. Observation DNS <= date de l'attestation
<= maintenant ; TTL DNS encore valable. SPF absent possible, jamais
inventé. Une politique DMARC p=reject seule ne suffit pas. Les copies
canoniques bornées du reçu et de l'instantané préviennent les mutations
des données appelantes pendant les callbacks de vérification, aussi
dans les deux modules autonomes. Douze tests ajoutés (dix combinés,
deux de mutation). CI requise.

Les deux callbacks restent des composants de confiance injectés de
fixture ; la séparation effective de leurs autorités et de leurs clés,
la validation DNSSEC indépendante, la résolution DNS réelle, la
vérification native sur l'hôte cible, et la liaison à une réception
IMAP réelle ne sont pas établies. La porte ne délivre aucun jeton de
production, ne s'intègre pas automatiquement aux cycles et ne retourne
aucun identifiant nominatif. Un succès indique uniquement la
concordance du contrat de simulation, non l'identité de la boîte,
le droit de publication ni la vérité de l'annonce.


## Tableurs des organisateurs — extension commune, sans activation

Le cahier des charges couvre XLSX, XLS, CSV et ODS sous réserve de
bibliothèques libres maintenues et d'une isolation native certifiée.
Ne jamais ouvrir les fichiers dans un moteur de calcul, exécuter des
macros/formules, suivre les liens externes, actualiser les données,
ou exporter des cellules brutes. Les contacts et les fichiers réels
restent hors Git, hors logs et hors artefacts publics.

Premier profil CSV de recherche hors ligne : UTF-8 (BOM facultatif),
virgule, point-virgule ou tabulation, en-têtes reconnus par alias et
dans tout ordre, colonne Type explicite, 100 kB, 20 lignes de données
et 18 colonnes. Aucun héritage, date implicite, cellule multiligne,
formule ou marqueur de formule, caractère invisible ou structure
ambiguë. Réutilise les règles de blocs et de tableaux HTML, y compris
les restrictions, changements d'événement, règles GO/PO et conflits.
Une annulation ou un report retient le tableau en revue : aucune
modification du catalogue. Les doublons exacts conservent leurs
numéros de ligne transitoires. Les liens ne sont que des indicateurs
de présence syntaxique, jamais suivis. Aucun résultat n'est une
autorisation de publication. Douze tests synthétiques ajoutés ; CI
à vérifier. Le module n'est pas branché au pipeline MIME.

Plan restant :
1. Sécuriser le transport et l'identification MIME/signature, les
   limites cumulées de taille et de décompression, le rejet des
   archives dangereuses (entrées, ratio, doublons, chemins, chiffrement),
   et les protections du worker isolé sans réseau ni secrets.
2. Lecteurs XLSX puis XLS et ODS : dépendances libres épinglées après
   revue, feuilles multiples, dates Excel 1900/1904, dates et heures
   typées, styles utiles, détection de colonnes par alias sans profil
   organisateur imposé. Refuser les formules (y compris leurs caches),
   liens externes, objets actifs, cellules/feuilles masquées ou
   fusionnées ambiguës, et les associations insuffisamment explicites.
   Ne pas utiliser un tableur de bureau en guise de parseur.
3. Enveloppe bornée de sortie du worker : identifiant privé de feuille,
   ligne/colonne, provenance de chaque champ, version du parseur,
   empreintes du message, document et extraction. Aucune valeur brute
   ni nom de feuille dans les rapports agrégés.
4. Adapters de qualification existants, file documentaire privée
   versionnée, rejeu exact, séparation application/clé/registre,
   déduplication inter-sources, enrichissements et changements
   d'événement soumis à preuve et revue. Aucun contournement Publisher.
5. Tests de non-régression, fixtures multi-feuilles et malveillantes,
   limites et isolement, vérification native sur hôte dédié. Aucun
   fichier réel en CI, aucun service payant, aucune activation,
   fusion, modification des schedulers ou connexion réelle.

Une source organisateur web doit être évaluée en lecture seule et
indépendamment du registre de confiance mail. Un échange positif
n'accorde ni statut maximal ni droit de publication. La surveillance
automatique reste en lecture seule.


## Préflight conteneurs ZIP XLSX/ODS — recherche hors ligne

ondes_mail_spreadsheet_zip contrôle les octets exacts avant tout futur
parseur XML. Plafonds provisoires : 384 000 octets compressés (transport
existant), 128 membres, 2 Mo décompressés par membre, 8 Mo cumulés,
ratio maximal 100 par membre. Vérifie le répertoire central borné,
les en-têtes locaux, tailles, CRC, ordre physique contigu sans
recouvrement, fin exacte du flux DEFLATE avec sortie bornée. Aucun
fichier extrait sur disque. Refuse chemins ambigus, doublons même
avec casse différente, liens symboliques, entrées spéciales, archives
multi-disques, ZIP64, commentaires, préfixes/suffixes, champs extra,
data descriptors, chiffrement et méthodes autres que STORE/DEFLATE.
Filtre les noms de membres actifs connus, exige les marqueurs minimaux
XLSX ou ODS (mimetype ODS exact, premier et stocké sans compression).

Seuls format, nombre de membres et taille décompressée retournés ;
diagnostics fixes sans nom ni contenu. Ce profil conservateur peut
refuser des fichiers légitimes, notamment des archives comportant
des entrées de répertoire ou des champs extra. Il ne valide ni XML,
DTD/entités, relations externes, manifestes, formules, contenu actif
dans le XML, ni intégrité sémantique du classeur. Ne pas considérer
un succès comme autorisation de lecture native ou de publication.
Le contrôle XML et l'intégration dans le worker isolé sont requis.
Le module ne traite ni XLS binaire ni CSV, n'est pas branché à MIME
et n'exécute aucun fichier réel. Seize tests synthétiques ajoutés ;
CI à confirmer. Aucun service payant, connexion, activation, fusion
ou changement de scheduler.


## Porte XML des conteneurs tableurs — profil minimal

Les CI CSV 48238115964 et ZIP 48238615598 sont réussies.
ondes_mail_spreadsheet_xml réutilise le préflight ZIP sur les mêmes
octets immuables, puis contrôle chaque membre autorisé. Expat de la
bibliothèque standard, UTF-8 uniquement, sans DTD, déclarations
d'entités, entités externes ni instructions de traitement. Limites
cumulées de 100 000 éléments et 512 déclarations de namespaces,
profondeur 40, 32 attributs par élément, 4096 caractères par valeur.
Aucun DOM général, téléchargement, calcul ou extraction sur disque.

XLSX : liste restrictive des parties (classeur, feuilles numérotées,
styles, chaînes partagées, thème standard, propriétés, relations et
types). Vérifie les racines, types de contenu, relations internes
explicites et couverture des parties ; refuse les relations externes,
cibles ambiguës, parties hors profil, formules même avec cache,
noms définis, objets, connexions, extensions et autres éléments
actifs connus. Les hyperliens structurés restent hors profil ; les
URL écrites comme texte ne sont pas suivies. ODS : profil limité
au contenu, styles, métadonnées et manifeste ; contrôle des entrées
du manifeste, refus des formules, liens, scripts et chiffrement.
Aucun contrôle de fidélité des cellules, association des identifiants
de feuilles aux relations, styles de dates ou expansions ODS à ce stade.
Les éléments connus sont filtrés, ce n'est pas une validation complète
des schémas XML ni une preuve exhaustive d'absence de contenu actif.

Quinze tests synthétiques ajoutés ; CI à confirmer. Les rapports
retournent seulement des compteurs. Des classeurs ordinaires peuvent
être retenus (hyperliens, fonctionnalités Excel avancées, paramètres
ODS, namespaces ou parties hors profil). La lecture de cellules et
l'intégration au worker isolé restent obligatoires ; aucun appel
MIME, aucune connexion, fusion, activation, dépense ou scheduler.


## Lecteur de cellules XLSX — répétition hors ligne

ondes_mail_xlsx_cells.read exige les deux préflights sur les mêmes
octets immuables avant la lecture XML des cellules. Résolution des
relations de feuilles, ordre du classeur (pas celui des noms de
fichiers), identifiants et noms uniques, couverture des relations.
Les noms de feuilles ne sortent pas ; indices de feuille et coordonnées
de ligne/colonne explicites, sans remplissage implicite. Chaînes
simples inline et partagées, nombres conservés sous forme lexicale,
booléens, cellules vides et dates ISO typées sous forme lexicale.
Index de style et système 1900/1904 conservés, sans interprétation
de style ni conversion de date ou d'heure. Les index de style ne sont
pas encore validés contre la table de styles. Refus des cellules de
formule (même avec cache), erreurs, rich text, valeurs échappées
OOXML, champs inconnus, feuilles/lignes/colonnes masquées, fusions et
coordonnées dupliquées ou non croissantes. Les restrictions et
contacts détectés dans les chaînes retenues bloquent tout le classeur.
La détection n'est pas exhaustive (métadonnées et formats hors profil).

Plafonds provisoires : 12 feuilles, coordonnées jusqu'à 250 lignes
et 64 colonnes, 4000 cellules et chaînes partagées, 500 caractères
par valeur et 100 000 caractères cumulés. Un classeur légitime peut
être retenu. Sortie nominative transitoire privée uniquement, aucune
journalisation ni persistance, aucune association événementielle.
Quatorze tests synthétiques ajoutés ; CI à confirmer. La CI XML
précédente était encore en cours au début de cette révision.
La lecture native isolée, les styles et dates Excel, la normalisation
des tables et la provenance durable restent à développer. Aucun
MIME, compte réel, Publisher, activation, fusion, dépense ou scheduler.


## Styles et dates XLSX — normalisation privée hors ligne

Les CI XML 48240003800 et cellules XLSX 48240388025 sont réussies.
ondes_mail_xlsx_typed.read réutilise le lecteur sur les octets exacts,
puis vérifie les index de style et une liste fermée de formats natifs
et personnalisés. Les formats inconnus de valeurs numériques,
durées, dates partielles, conflits de type et héritages de styles
ambigus sont retenus ; aucun chiffre n'est interprété par magnitude.
Les styles de lignes/colonnes non triviaux restent hors profil.
Les nombres et pourcentages restent lexicaux ; seule une devise EUR
explicite dans un format reconnu permet la conversion exacte en
centimes, sans arrondi. Aucun tarif déduit d'un nombre seul.

Systèmes 1900 et 1904 : rejet du jour fictif 60 de 1900, dates
hors calendrier, fractions dans une date seule, heures hors jour.
Les dates ISO typées sont validées calendriquement, sans fuseau
implicite. Les heures/dates-heures doivent tomber sur une minute ;
tolérance d'une milliseconde pour la sérialisation décimale, sans
report au jour suivant ni troncature des secondes. Les coordonnées
et l'identifiant de format sont conservés dans le résultat privé
transitoire. Une anomalie retient tout le classeur.

Quinze tests synthétiques ajoutés ; CI à confirmer. Ce profil ne
reproduit pas le rendu Excel, n'atteste pas les polices/visibilité
complète et n'interprète ni toutes les chaînes de format ni les
styles hérités complexes. Aucun parseur de tableaux événementiels,
preuve durable, worker isolé ou raccord MIME à ce stade. Aucun
accès réel, activation, fusion, dépense ou scheduler.


## Reconnaissance des tables événementielles — premier adaptateur XLSX

ondes_mail_spreadsheet_events.analyze_xlsx utilise le lecteur typé,
puis une couche de lignes commune destinée aux futurs adaptateurs.
Première ligne non vide d'une feuille = en-têtes, ou légende explicite
Concerts/Festivals/Sorties/Lieux permanents suivie des en-têtes.
Type obligatoire par ligne sans légende ; aucun type déduit d'un
nom d'artiste ou du nom de la feuille. Alias et ordre libres dans
une liste fermée, colonnes inconnues ou redondantes retenues.
Une ligne = une revendication ; aucune propagation des cellules,
aucune jonction entre lignes/feuilles. Toutes les feuilles doivent
être interprétables ; toute anomalie retient le classeur entier.
Réutilise parse_block, les règles GO/PO et la granularité de
conflits des tableaux HTML. Doublons exacts internes réduits avec
toutes leurs origines ; aucun doublon inter-sources confirmé.

Dates/heures natives explicites et colonne combinée Date et heure,
tarif EUR typé ou nombre sous en-tête EUR explicite uniquement.
Les URL restent des indicateurs de présence, jamais ouvertes.
Les statuts autres que confirmé/programmé/maintenu sont retenus,
sans autorité de correction. Provenance transitoire feuille/ligne/
colonne par champ normalisé, y compris devise et date/heure issues
d'une même cellule. Pas d'empreinte durable, pas de sortie publique.
Plafond 200 lignes événementielles et 18 colonnes d'en-tête.
Quatorze tests synthétiques ajoutés ; CI à confirmer. La CI des
styles était encore en cours au début de cette révision. CSV n'est
pas encore migré vers ce contrat ; XLS/ODS, cellules fusionnées,
formats non reconnus, vrais changements et worker isolé restent
à développer. Aucun MIME, accès réel, activation, fusion, dépense
ou scheduler.


## Lecteur ODS minimal — adaptateur événementiel commun

La CI des styles Excel 48243921122 est réussie ; la CI de la
reconnaissance XLSX 48244638635 était en cours au début du lot.
ondes_mail_ods_cells.read exige les préflights ZIP/XML sur les
mêmes octets et lit le sous-ensemble ODF 1.2/1.3 sans styles,
sans moteur bureautique. Plusieurs feuilles ordonnées, coordonnées
explicites, chaînes simples, nombres, pourcentages, booléens,
dates et heures typées, devise EUR explicite en centimes exacts.
Répétitions de cellules/lignes vides bornées sans matérialisation ;
les répétitions non vides, fusions, styles, feuilles masquées et
affichages divergents sont retenus. Limites 12 feuilles, 250 lignes,
64 colonnes, 4000 cellules logiques, y compris les répétitions vides.
Aucun nom de feuille dans la sortie. Les restrictions détectées
retiennent tout le classeur.

Le profil n'accepte que mimetype, content.xml et manifeste, sans
styles, paramètres ni métadonnées supplémentaires ; les cellules
non textuelles avec paragraphes d'affichage restent hors profil.
Les fichiers ODS courants générés par LibreOffice sont donc
susceptibles d'être refusés : extension sur fixtures représentatives
obligatoire avant toute qualification de compatibilité réelle.
analyze_ods raccorde la sortie typée au même contrat de lignes que
XLSX, sans nouvelle règle éditoriale. Quatorze tests synthétiques
ajoutés, CI à confirmer. Aucune connexion, aucune intégration MIME
ou worker réel, aucune fusion, dépense ou activation.


## Mutualisation CSV — contrat événementiel commun

La CI de la reconnaissance XLSX 48244638635 est réussie ; celle du
lecteur ODS 48245334214 était en cours au début de ce lot.
ondes_mail_csv_research conserve son contrôle UTF-8, les trois
séparateurs, les limites 100 kB/20 lignes/18 colonnes, l'en-tête
Type obligatoire, les lignes rectangulaires et les protections
historiques. Les cellules CSV restent toutes textuelles. Les alias
et les conflits d'en-têtes réutilisent désormais la couche commune ;
plus de seconde extraction des événements via HTML. Le contrat
CSV v1 conserve rowProvenance, duplicateBlocks et le diagnostic
historique de conflit ; fieldProvenance ajoute feuille logique 1,
ligne et colonne par champ, en conservant toutes les origines.
L'en-tête EUR explicite autorise seulement les décimaux textuels
simples en euros ; aucun nombre sans devise n'est interprété.
Date et heure textuelle combinée : ISO local explicite validé,
sans secondes significatives ni fuseau. Ces règles sont communes
aux trois formats. Dix tests synthétiques ajoutés, dont parité
exacte des événements et preuves CSV/XLSX/ODS ; CI à confirmer.
Le plafond CSV historique n'est pas élargi. Aucun raccord MIME,
preuve durable, lecteur XLS ou élargissement de compatibilité ODS
réelle dans ce lot. Aucune fusion, activation, connexion, dépense
ou changement de scheduler.


## XLS historique — premiers préflights binaires séparés

Candidats libres étudiés (9 décembre 2026) : olefile 0.47 (publication
1 décembre 2023) pour CFB/OLE et xlrd 2.0.2 (14 juin 2025) pour BIFF.
Documentation : https://olefile.readthedocs.io/en/latest/olefile.html
et https://pypi.org/project/xlrd/. La cadence de maintenance est faible ;
aucune dépendance n'est approuvée ni installée à ce stade. xlrd ignore
les formules mais peut restituer leur cache : insuffisant sans contrôle
préalable. Revue des versions, vulnérabilités, licences, intégrité des
paquets et isolation obligatoire avant adoption.

ondes_mail_xls_preflight contient deux portes de recherche distinctes :
header_preflight vérifie l'en-tête CFB v3 (secteurs 512, taille maximale
384 kB, DIFAT interne, références bornées), pas les chaînes FAT/MiniFAT,
le répertoire ni les flux. stream_preflight travaille sur un flux BIFF8
synthétique fourni séparément ; aucune extraction de flux depuis CFB
et aucune liaison entre les deux contrôles. Vérifie limites de taille,
enregistrements, BOF/EOF, feuilles visibles de type worksheet et
correspondance exacte des offsets BoundSheet8. Liste fermée de types
d'enregistrement candidats ; formules, liens externes, macros, chiffrement,
objets et inconnus retenus, CONTINUE non pris en charge. Les payloads
passifs ne sont pas validés sémantiquement : aucune certification
d'absence de contenu actif ni autorisation de lecture native.
Références : MS-CFB en-tête et MS-XLS By Number/BOF/BoundSheet8.

Quinze tests synthétiques ajoutés ; CI à confirmer. Prochaine étape :
contrôle du graphe CFB et extraction unique Workbook liée aux octets,
validation des payloads BIFF et lecteur isolé, fixtures représentatives.
Aucun XLS réel, aucune dépendance nouvelle, aucune intégration MIME,
connexion, activation, fusion, dépense ou changement de scheduler.


## Extraction CFB v3 liée au préflight BIFF8

ondes_mail_xls_cfb relie les contrôles binaires sur les mêmes octets.
Profil strict : répertoire Root Entry + Workbook unique, sans autre
entrée (même inaccessible), sans stockage incorporé ni flux de
métadonnées. Vérification des secteurs FAT, chaînes de répertoire,
flux normal et mini-stream/MiniFAT, bornes, cycles, chevauchements,
tailles exactes, marqueurs et secteurs orphelins. Les secteurs libres
et marges de flux doivent être nuls. Aucun accès disque ni extraction
native. Le flux Workbook extrait en mémoire est immédiatement soumis
au contrôle BIFF8 ; seul un rapport agrégé est destiné au diagnostic.
La fonction interne workbook_bytes ne doit jamais journaliser ou
persister ses octets. Quinze tests synthétiques ajoutés.

Ce profil peut refuser la plupart des XLS de bureautique qui incluent
SummaryInformation ou DocumentSummaryInformation, des entrées inutilisées
non nulles ou des marges non nulles. Il ne valide pas les payloads BIFF
autorisés, les styles, les cellules ou la fidélité de rendu ; aucun
lecteur réel ni bibliothèque externe approuvés. Les deux CI précédentes
étaient en cours au début du lot. Nouvelle CI à confirmer. Aucune
intégration MIME, accès réel, activation, fusion, dépense ou scheduler.


## Lecteur BIFF8 synthétique — premier adaptateur XLS

Les CI de préflight 48246850695 et CFB 48247492257 sont réussies.
ondes_mail_xls_cells exige l'extraction CFB puis le contrôle BIFF8
sur le flux exact. Profil sémantique fermé : CODEPAGE 1200, Date1904,
BoundSheet, SST simple sans continuation/rich text, Format et XF
très restrictifs (parent neutre, aucun style visuel complexe),
Dimensions, Number, RK, LabelSst, Blank et BoolErr sans erreur.
Tout autre enregistrement, même autorisé au préflight, est retenu.
Coordonnées bornées, unicité, compte de références SST et ordre
BoundSheet vérifiés. Réutilise la normalisation numérique et temporelle
XLSX, et les gardes de confidentialité. Aucune conversion par magnitude,
aucun calcul de formule ni lecture de cache. analyze_xls transmet
le résultat au contrat événementiel commun, sans autorité publique.
Quatorze tests synthétiques ajoutés ; CI à confirmer.

Attention : ce sous-ensemble ne représente pas encore un XLS
bureautique ordinaire. Les enregistrements Font, Row, ColInfo,
MulRK, Continue, styles normaux complexes et flux de métadonnées
CFB restent hors profil. Aucune compatibilité Excel/LibreOffice
réelle revendiquée, aucune bibliothèque externe adoptée. Revue
des spécifications, dépendances maintenues et corpus représentatif
indispensables avant d'élargir ou de qualifier ce format.
Documentation Microsoft MS-XLS : SST, XLUnicodeRichExtendedString,
LabelSst, Format et XF. Aucune intégration MIME ou worker réel,
aucun accès réel, activation, fusion, dépense ou scheduler.


## Fusions verticales XLSX — premier profil explicite

La CI du lecteur XLS 48266934295 est réussie. Le lecteur XLSX
retient désormais la géométrie des fusions verticales vérifiées,
sans copier les cellules à la lecture. Plafonds : 32 fusions par
feuille, hauteur 32, 256 coordonnées cumulées par classeur.
Refus des fusions horizontales, chevauchements, limites invalides,
ancres absentes et valeurs dissimulées sous une fusion. Le lecteur
typé conserve la géométrie sans changer les coordonnées.

Seul le moteur commun applique ensuite les fusions, pour les
colonnes date, salle/lieu et ville/commune, sous les en-têtes.
Chaque ligne couverte doit déjà exister et déclarer un artiste
ou titre textuel indépendant ; aucune ligne n'est générée.
Les autres colonnes, en particulier artiste, titre, tarif, horaire,
statut et lien, ne sont jamais propagées. L'origine du champ
copié reste la cellule d'ancrage et inclut les coordonnées cibles
ainsi que les bornes de la fusion. Aucun remplissage de cellule
vide hors fusion. Les conflits et anomalies retiennent tout le
classeur. Douze tests synthétiques ajoutés ; CI à confirmer.
ODS et XLS conservent le refus des fusions. Aucun changement de
provenance durable, accès réel, MIME, activation, fusion Git,
dépense ou scheduler.


## Fusions verticales ODS — extension du contrat XLSX

Le commit 3258046e et sa CI 48272859172 valident le premier
profil XLSX. Le lecteur ODS réutilise maintenant la même géométrie
verticalMerges et la même qualification événementielle. Une ancre
number-rows-spanned doit être non vide, unique et limitée ; chaque
position couverte doit avoir un covered-table-cell explicite, vide
et sans attribut, sans répétition. Aucun recouvrement, cellule
ordinaire sous une fusion, fusion horizontale, ancre vide ou
position couverte orpheline. Plafonds communs de 32 fusions par
feuille, hauteur 32, 256 coordonnées fusionnées par classeur.
Les lecteurs ne propagent pas les valeurs ; la couche commune
autorise seulement date, salle, commune, sur des lignes possédant
déjà une identité indépendante. Provenance de l'ancre et de la
cible conservée. Dix tests synthétiques ajoutés ; CI à confirmer.
Le profil ODS reste très restrictif, XLS fusionné hors profil.
Aucune activation, fusion Git, connexion réelle, dépense ou
modification de scheduler.


## Fusions verticales XLS — sous-ensemble BIFF8

Le lecteur XLS accepte un seul enregistrement MergeCells (0x00E5)
par feuille après ses cellules, avec compte et longueur exacts,
Ref8 bornées aux Dimensions, plages verticales disjointes, ancre
non vide et aucune valeur dans les positions couvertes. Une cellule
Blank explicite est admise. Les limites communes s'appliquent
(32 plages par feuille, hauteur 32, 256 coordonnées au total).
Aucune copie dans le lecteur ; verticalMerges est interprété par
la couche commune avec les mêmes restrictions date/salle/commune
et la preuve ancre/cible. Ref8 et MergeCells : spécifications
MS-XLS 2.5.208 et 2.4.168 (Microsoft Learn). Douze tests synthétiques
ajoutés, CI à confirmer. Les classeurs réels et plusieurs records
MergeCells ne sont pas encore qualifiés. Aucun accès réel,
activation, fusion Git, dépense ou modification de scheduler.


## Changements événementiels — circuit CSV distinct, recherche privée

La CI 48287130309 du commit e26326e4 est réussie (fusions XLS).
ondes_mail_spreadsheet_changes.analyze_csv est une entrée hors ligne
distincte, sans modification du pipeline d'annonces. En-têtes Type,
Statut, Date initiale/Ancienne date, Salle, Ville et identité
artiste/titre ; Nouvelle date explicite et différente pour un
report, interdite pour une annulation. Statut exact Annulé(e) ou
Reporté(e), aucune déduction par disparition d'une ligne. Les
gardes confidentialité et contacts restent actifs sur tout le
document ; les mentions de changements hors statut sont retenues.
Réutilise le lecteur CSV borné et parse_block pour l'identité
initiale, sans preuve de correspondance avec le catalogue. Doublons
exacts conservent les coordonnées, conflits retiennent tout.
Résultat private_change_research, mutationAllowed=False,
publicationAllowed=False ; vérification indépendante obligatoire.
Douze tests synthétiques ajoutés, CI à confirmer. Ce premier
profil ne traite que CSV, sans changements de lieu, horaire ou
programmation, ni report sans nouvelle date. XLSX/ODS/XLS restent
en quarantaine sur les mentions de changement. Aucun raccord
MIME, aucune mutation, authentification ou preuve durable,
activation, fusion, dépense ou scheduler.


## Changements événementiels multiformats — profil privé séparé

La CI CSV 48294841779 est réussie. Les lecteurs XLSX/ODS/XLS
exposent un mode interne explicite _change_research, avec une
classification distincte private_change_typed_cell_research
incompatible avec le moteur de découverte normal. Les gardes
confidentialité, contacts, sécurité, limites et structure restent
actifs. Seuls les quatre mots de statut exacts Annulé(e) / Reporté(e)
peuvent traverser ce mode ; leur rôle de colonne est ensuite
obligatoirement validé. Les autres champs et noms de feuilles
gardent les protections historiques. Les lecteurs ordinaires
restent en refus par défaut. Le circuit changes réutilise claim
pour tous les formats, conserve feuille/ligne/colonne, accepte
dates natives explicites et dates textuelles validées, retient
les fusions, conflits, lignes incomplètes et champs inconnus.
Douze tests synthétiques ajoutés (parité des quatre formats,
non-régression des gardes, provenance, scope GO/PO), CI à confirmer.
Aucune modification de catalogue, autorité d'identité ou preuve
durable. Pas de report sans date, changement de lieu, horaire,
programmation ou qualification des fichiers réels à ce stade.
Aucune connexion, activation, fusion, dépense ou scheduler.


## Provenance durable des cellules — répétition locale scellée

La CI 48296739783 des changements multiformats est réussie.
ondes_mail_spreadsheet_proofs réutilise le HMAC par application,
la sérialisation canonique et le stockage SQLite privé existants.
Le module exige FixtureSource exact et le marqueur de répétition.
Une enveloppe synthétique multipart/mixed à deux parties (texte
simple + unique tableur explicitement nommé et typé) est relue ;
aucune revendication ni coordonnée fournie de l'extérieur. Les
lecteurs sont choisis selon un mode explicite discovery/changes.
Le manifeste scellé conserve profil versionné, empreintes message,
pièce jointe et extraction, référence fixture, empreintes des
revendications et des champs avec coordonnées ancre/cible, et
expiration. Pas de valeur de cellule, nom, date événementielle,
adresse, URL, nom de fichier ou octet de document dans la base.
Le rejeu réextrait les mêmes octets et compare l'intégralité du
manifeste et son HMAC ; pas d'actualisation silencieuse des
preuves. Durée 30 jours et purge bornée (suppression logique
SQLite ; aucune suppression mail). Onze tests synthétiques ajoutés.

Ce n'est pas encore un reçu IMAP : receiptVerified=False,
senderAuthenticated=False, publicationAllowed=False. Pas de
preuve d'identité organisateur, de liaison aux reçus collectés,
de certification du worker, d'intégration MIME générale, de
registre public ou de rapprochement catalogue. Profil versionné
à incrémenter à chaque changement sémantique ; pas de hash de
binaire ou attestation du code. Les coordonnées sont conservées
dans la base privée, et les preuves ne protègent pas contre un
opérateur possédant la clé ou une restauration intégrale de la
base. CI à confirmer. Aucune activation, connexion réelle,
fusion, dépense ou modification de scheduler.

Correctif de relecture : purge par curseur, conservation d'au plus MAX_PURGE identifiants en mémoire, contrôle de chaque sceau avant toute suppression. Un test supplémentaire vérifie la limite et le rollback sur corruption. CI à confirmer.


## Intégration MIME tableurs — entrée fixture et worker isolé

Les CI de provenance 48298763721 et de purge 48298906579 sont
réussies. Nouvelle entrée explicite analyze_spreadsheet_fixture
dans ondes_mail_mime_pipeline, exclusivement FixtureSource.
Réutilise l'enveloppe étroite de spreadsheet_proofs. Le pipeline
ordinaire et la liste DOCUMENT_TYPES du collecteur restent inchangés.
Le launcher documentaire Bubblewrap accepte 16 modes fixes
(format, application, discovery/changes) et monte uniquement les
17 modules Python nécessaires au tableur, en lecture seule,
sans état, collecteur ni registre. Le worker applique les mêmes
vérifications namespaces/capacités/montages/réseau/limites avant
lecture et contrôle les nouveaux montages. Aucun fallback hôte.
Protocole JSON canonique borné à 2048 octets : empreinte SHA-256
du fichier, mode, version, statut, compteurs, diagnostics fixes
et autorisations toutes fausses. L'hôte contrôle ce contrat, sans
exposer empreinte, texte ou événements. Le SHA lie le résultat
aux octets mais ne certifie pas le worker. Pas de preuve durable
créée depuis ce chemin, et le module de preuves existant reste
une répétition directe sur fixtures. Quatorze tests synthétiques
ajoutés, dont tests doubles explicites du sandbox ; CI à confirmer.
Aucune exécution réelle de Bubblewrap revendiquée. Le préflight
du worker déployé, les tests de compatibilité bureautique réelle
et le raccordement des preuves aux reçus restent obligatoires.
Aucune modification de la collecte réelle, activation, fusion,
dépense, scheduler ni accès mail.


## Rapprochement tableurs/catalogues — répétition en lecture seule

La CI 48323181179 du commit fc65b8d5 est réussie. Le nouveau
module ondes_mail_spreadsheet_qualification réutilise le contrat
de preuve local et les diagnostics existants referral_consumer,
GO (NameIndex, lieux, concerts, festivals) et PO (qualification
éditoriale, sorties et lieux). Relecture des octets MIME exacts,
recalcul du manifeste scellé, comparaison HMAC, expiration et
relecture finale de la référence. Aucun champ de revendication
fourni par l'appelant, aucun résultat nominatif, aucune mutation.
Les correspondances sont uniquement des indices de collision ;
pas de décision de doublon ni suppression, pas de fusion de
sources ou de qualification web effective. Le mode changements
reste séparé et rapporte seulement des indices de correspondance
de l'identité initiale. Un résultat PO sans horaire explicite
ne peut pas être un indice de séance exacte.
Limite 40 revendications par répétition. Dix tests ajoutés,
CI à confirmer. Ce chemin utilise exclusivement les fixtures
locales et les instantanés synthétiques fournis par le caller ;
le manifeste n'est pas encore lié au worker isolé ou au reçu
authentifié. Aucune exécution réelle, activation, fusion,
accès mail, dépense ou scheduler.


## Correctif du faux positif téléphone entre dates de tableur

La CI 48334309304 du rapprochement a échoué sur un seul test :
test_festival_existing_edition. 4613 tests exécutés, 1 échec,
3 ignorés. Reproduction de la regex PERSONAL : deux cellules
2027-06-01 et 2027-06-03 jointes par une espace produisent
la sous-chaîne 06-01 2027-06, assimilée à un téléphone.
Le nouveau garde spreadsheet_guards contrôle chaque cellule
individuellement, puis le texte agrégé. Seulement pour la recherche
agrégée de téléphone, une cellule entière ISO correspondant à une
date valide est remplacée par une frontière non numérique.
Les autres valeurs, dates invalides, restrictions et changements
restent contrôlés, y compris les numéros répartis sur des cellules
adjacentes. Le garde HTML ordinaire n'est pas modifié.
Réutilisation CSV, lecteurs classeurs et circuit changements.
Six tests ciblés ajoutés, CI à confirmer. Aucun assouplissement
des exigences de correspondance festival, aucun accès réel,
activation, fusion, dépense ou scheduler.


## Correctif du contrôle de confidentialité — correspondances bornées

CI 48352307287 : 4619 tests exécutés, 1 échec, 3 ignorés.
Le test festival initial passe, mais la substitution d'une date valide
masquait une correspondance traversant une date invalide voisine.
Le texte agrégé n'est désormais jamais modifié pour la recherche de
contacts. Seules les correspondances entièrement contenues dans deux
cellules ISO valides adjacentes et traversant leur séparation sont
exemptées ; toute correspondance impliquant une autre cellule est
refusée. Reprise de la recherche après le début de chaque correspondance
exemptée pour contrôler aussi les correspondances qui se chevauchent.
Les gardes individuels et autres contrôles restent inchangés.
Un test supplémentaire couvre trois dates, les dates invalides,
les cellules de texte et un numéro adjacent à une paire de dates.
CI à confirmer ; aucun accès réel, activation, fusion ou scheduler.


## Répétition inter-étapes multiformats — cohérence des contrats

CI 48355164748 : 4620 tests exécutés, 3 ignorés, aucun échec ;
contrôle GPS P'tites Ondes 20 tests. Le correctif dates est validé.
Nouveau module de tests test_ondes_mail_spreadsheet_cross_stage :
matrice de 24 cas positifs (quatre formats et six profils :
concert, festival, sortie, lieu permanent, report GO, annulation
PO), trois cas négatifs dédiés aux restrictions, indisponibilité
du worker, mauvais périmètre et mauvais mode. Compare sur le même
message fixture les compteurs du protocole worker, les preuves
scellées, le rejeu, la répétition de rapprochement, les routes,
l'idempotence et l'absence de mutation catalogue/referrals.
Ne pas confondre cette répétition avec une admission de bout en
bout réellement isolée : sandbox_output est doublé dans les tests,
le registre et la qualification reparsent indépendamment les
fixtures sur l'hôte. L'égalité des compteurs n'atteste pas l'égalité
du contenu extrait. Liaison cryptographique worker/preuve,
reçu authentifié et certification d'un hôte Bubblewrap restent
des prérequis, ainsi que des fichiers bureautiques représentatifs.
Neuf méthodes de test ajoutées ; CI à confirmer. Aucun changement
du code de production, activation, fusion, accès mail ou scheduler.


## Liaison cryptographique worker/preuve — répétition synthétique

CI 48358229082 réussie. Protocole worker v2 : engagement SHA-256
transitoire du résultat canonique complet (y compris les coordonnées),
lié au format, application, finalité, profil et digest du fichier.
Le mode explicite worker_bound exige l'appel au launcher, valide
la réponse, puis compare les compteurs ET l'engagement à la relecture
locale strictement fixture. Aucun fallback si le worker est retenu.
Le registre ne conserve qu'un HMAC du rapport lié à l'extraction
et au message ; aucun digest non clé du contenu ni rapport brut.
Identifiants distincts des preuves historiques ; aucun accès à la
clé HMAC par le worker. Le rejeu et le rapprochement liés exigent
à nouveau la concordance et la preuve scellée ; ne peuvent utiliser
une preuve historique seule. Sept tests synthétiques ajoutés, CI
à confirmer. Ceci ne prouve ni l'isolation réelle ni la sincérité
d'un worker compromis ; aucune attestation de binaire, ni lecture
réelle autorisée. La relecture hôte reste limitée à ces fixtures ;
une chaîne de production devra éviter cette relecture hors sandbox.
Aucune activation, fusion, accès mail, dépense ou scheduler.


## Audit de compatibilité bureautique — vrais producteurs, données fictives

CI 48360272041 réussie (liaison worker/preuve). Nouveau outil
explicite python -m scripts.ondes_mail_spreadsheet_office_audit :
douze cas, deux applications, CSV stdlib, XLSX openpyxl et
XlsxWriter, XLSX/ODS/XLS LibreOffice. Génère uniquement les lignes
fixes synthétiques dans des répertoires temporaires, puis vérifie
les gates ZIP/XML/CFB/BIFF, la lecture typée et la parité exacte
des événements ET des coordonnées par rapport au CSV. Diagnostic
agrégé par étape, sortie non nulle si held/unavailable/mismatch.
Aucune installation ni appel automatique ; six tests unitaires
sur fixtures et doubles de générateurs ajoutés, CI à confirmer.

Constats structurels locaux du 9 décembre 2026 : cinq classeurs
fictifs générés avec openpyxl 3.1.5, XlsxWriter 3.2.9 et LibreOffice
25.2.3.2. Le XLSX openpyxl contient definedNames vide, interdit
actuellement par le gate XML. LibreOffice XLSX utilise des flags
ZIP 0x808 (data descriptor) hors profil et extLst dans workbook.
LibreOffice ODS contient des entrées répertoire et des membres
hors allowlist ; XLS contient des flux auxiliaires CompObj/Ole
hors profil CFB à flux unique. XlsxWriter : aucun de ces obstacles
identifié à l'inspection, admission exacte non mesurée.
Le clonage GitHub local a échoué (DNS) : ces constats ne sont
pas une exécution des lecteurs exacts sur les fichiers générés.
Aucun garde affaibli. Microsoft Excel non testé. Les bibliothèques
optionnelles ne sont pas des dépendances de production et le
banc d'essai ne certifie pas Bubblewrap. Aucun accès mail,
activation, fusion, dépense ou scheduler.


## Compatibilité XLSX — métadonnées passives strictement vides

CI 48363659959 du banc d'essai réussie. Inspection locale de
fichiers synthétiques générés par openpyxl 3.1.5 et XlsxWriter
3.2.9 : openpyxl écrit definedNames, workbookProtection et
numFmts count="0" vides ; XlsxWriter ne présente pas les deux
premiers. Exception XML uniquement pour les noms exacts
definedNames/workbookProtection dans le namespace OOXML attendu,
enfant direct du workbook, unique, sans attribut ni enfant ni
texte non blanc. Le lecteur de cellules contrôle également
ces contraintes. La collection numFmts vide n'est admise
qu'avec count="0" explicite ; autres comptages inchangés.
Cinq tests ciblés ajoutés. Plages nommées, formules, liens
externes, protection non vide et autres extensions restent
refusés. CI à confirmer. Pas encore de mesure d'admission
sur un classeur complet généré ; aucun accès mail, activation,
fusion, dépense ou scheduler.


## Premier classeur XLSX complet de producteur

CI 48380964422 réussie. Échantillon généré localement avec openpyxl
3.1.5 : un concert fictif, neuf membres ZIP natifs, 4940 octets.
Archive exacte encodée en Base64 et accompagnée de la procédure
de génération, de la taille et du SHA-256. Aucun fichier réel
d'organisateur. Quatre tests vérifient l'intégrité, la parité
événement/coordonnées avec le CSV, le protocole worker synthétique
et le refus du périmètre PO. Aucun changement de garde, aucune
nouvelle dépendance et aucun scheduler. Le clone local reste
indisponible (DNS) ; les résultats d'admission sont à confirmer
dans la CI. Ce cas ne valide pas Microsoft Excel, XlsxWriter,
LibreOffice, le worker isolé ou tous les fichiers openpyxl.


## Classeur openpyxl complet — police et système d'écriture

CI 48383665689 : 4651 tests, 2 échecs (parité et protocole worker
du même classeur), 3 ignorés. Intégrité de la fixture validée.
Le rejet est au gate XML. Inspection d'un thème openpyxl 3.1.5
local, CRC 239c5c99, taille 10140 octets, concordant avec le membre
du classeur archivé : 58 éléments DrawingML font possèdent les
attributs script et typeface. script représente le système
d'écriture (Jpan, Arab, etc.), pas un script exécutable.
Exception bornée au chemin exact theme/themeElements/fontScheme/
majorFont|minorFont/font, namespace DrawingML, deux attributs
non qualifiés script/typeface, code de quatre lettres et police
non vide bornée. Aucun enfant ni texte non blanc. Le blocage
global des scripts, attributs actifs et ressources reste intact.
Un test ciblé couvre les deux branches et les contournements.
Les tests du classeur complet sont conservés sans changement.
CI à confirmer ; pas de certification d'isolation ni d'accès
réel aux mails. Aucun merge, activation, scheduler ou dépense.


## Deuxième classeur XLSX complet : XlsxWriter

CI 48386686587 réussie, incluant la parité et le protocole worker
du fichier openpyxl intégral. Nouveau classeur fictif local
généré par XlsxWriter 3.2.9, 5385 octets, dix membres ZIP,
table de chaînes partagées native (contrairement à openpyxl).
Quatre tests sur les octets originaux avec taille et SHA-256,
parité événement/coordonnées, protocole et refus PO.
Aucun garde modifié, aucune dépendance ajoutée. Validation CI
à confirmer. Les essais ne certifient ni Microsoft Excel ni
l'isolation réelle. Aucun merge, activation, scheduler ou dépense.


## LibreOffice XLSX — descripteurs ZIP signés

CI 48389326443 réussie : le classeur XlsxWriter complet est validé.
Observation locale sur un XLSX LibreOffice généré depuis les deux
lignes fictives : dix entrées, flags 0x808, CRC et tailles locaux
nuls, descripteurs signés PK 07 08 de 16 octets après les données.
Le gate ZIP accepte désormais uniquement pour XLSX cette variante
32 bits deflate, avec placeholders locaux nuls et correspondance
exacte CRC/tailles du descripteur et du répertoire central.
La décompression bornée et le contrôle CRC du contenu restent
obligatoires ; disposition contiguë incluant les descripteurs.
ZIP64, descripteurs non signés, streaming stored, flags actifs,
fichiers ODS à descripteurs, données parasites et bombes restent
hors profil. Six tests ciblés ajoutés, CI à confirmer.
Le classeur LibreOffice complet n'est pas encore validé par les
lecteurs : autres obstacles XML possibles. Aucun accès aux mails,
merge, activation, scheduler ou dépense.


## LibreOffice XLSX — extension de syntaxe et types inutilisés

CI 48391691443 réussie. Inspection locale du classeur généré par
LibreOffice 25.2.3.2 : workbook/extLst/ext avec URI
{7626C862-2A13-11E5-B345-FEFF819CDC9F}, et unique enfant
loext:extCalcPr stringRefSyntax="CalcA1". Admission uniquement de
cette arborescence exacte, unique, sans texte non blanc, attribut
ou enfant supplémentaire. Recontrôle par le lecteur de cellules.
Aucun moteur de calcul ne consomme cette indication. Les autres
extensions restent refusées. Types Default PNG/JPEG exacts admis
dans Content_Types, sans modification de l'allowlist des membres :
aucune image, ressource ou relation externe acceptée par ce biais.
Deux méthodes de test couvrent les formes positives et les
variantes invalides ; CI à confirmer. Les réglages d'impression
et les styles/dates natifs observés dans le fichier LibreOffice
restent à traiter. Aucun merge, activation, accès mail, scheduler
ou dépense.


## LibreOffice XLSX — impression passive et date native

CI 48395429201 réussie. Inspection du fichier local généré
avec LibreOffice : paramètres printOptions/pageSetup par défaut
et headerFooter avec deux modèles exacts (nom de feuille et
numéro de page). Admission limitée à ces valeurs observées,
sans texte libre, code image, relation, enfant ou attribut
supplémentaire ; aucun rendu ni interprétation.
Le format yyyy\-mm\-dd est reconnu explicitement comme date.
Un parent de format personnalisé exactement General est
équivalent au format général intégré pour la règle d'héritage
sans indicateur explicite. Un parent numérique 0/0.00, une
date différente ou applyNumberFormat=false contradictoire
restent refusés. Les dates fractionnaires restent refusées.
Deux méthodes de test couvrent les cas légitimes et invalides.
CI à confirmer. Ce profil d'impression volontairement étroit
ne valide pas tous les réglages bureautiques. Classeur LibreOffice
complet encore à intégrer aux tests. Aucun accès mail, fusion,
activation, scheduler ou dépense.


## Classeur LibreOffice XLSX intégral

CI 48397940346 réussie : paramètres d'impression et dates
natives validés sur fixtures ciblées. Ajout du véritable fichier
fictif local LibreOffice 25.2.3.2 (5678 octets), sans réécriture,
SHA-256 a22b6e50ad1572b060152b87f870aae383ae26e533381d0b3387537f4ffd1124.
Dix membres ZIP, flags 0x808, chaînes partagées et date B2 native.
Quatre tests sur les octets originaux : intégrité, parité
événement/coordonnées, protocole worker synthétique, refus PO.
Aucun garde modifié ni dépendance ajoutée. Admission complète
à confirmer en CI ; pas de certification d'isolation réelle
ni de compatibilité universelle. Aucun merge, activation,
accès mail, scheduler ou dépense.


## LibreOffice XLSX intégral — relation des propriétés générales

CI 48401009094 : 4670 tests exécutés, 4665 réussis, deux échecs
et trois ignorés. Les deux échecs concernent le classeur
LibreOffice intégral (parité et protocole worker), diagnostic
spreadsheet_xml_relationship. L'intégrité et la structure ZIP
sont validées. Inspection des octets de _rels/.rels du fichier
archivé : URI non canonique
http://schemas.openxmlformats.org/officedocument/2006/relationships/metadata/core-properties
pour docProps/core.xml. Exception exacte, limitée à cette
relation interne racine et à ce membre passif déjà autorisé ;
aucune normalisation générale, aucun téléchargement. Les
contrôles de type, destination, intégrité, doublons et mode
interne restent obligatoires. Deux méthodes de test couvrent
l'URI canonique, sa variante exacte et les détournements
(attribution à la feuille/classeur, URI approchée, relation
externe, doublon et mauvais XML). Les tests du classeur
original sont conservés sans changement. CI à confirmer.
Aucune activation, fusion, modification du scheduler, accès
aux mails ou dépense.


## LibreOffice ODS — enveloppe ZIP observée

CI 48477936694 réussie : le troisième classeur XLSX complet
(LibreOffice) est validé. Nouveau fichier ODS fictif généré
localement depuis les deux lignes du CSV de référence.
Inspection : quinze membres, mimetype initial non compressé,
sept répertoires Configurations2 vides, six membres XML/RDF
deflate avec descripteurs signés et une miniature PNG stockée.
L'enveloppe ZIP reconnaît désormais les sept chemins exacts de
répertoires vides, sans contenu, compression, lien symbolique
ni descripteur, et interdit tout autre chemin Configurations2.
Les descripteurs signés ne sont admis que pour les six membres
observés (styles.xml, content.xml, meta.xml, settings.xml,
manifest.rdf, META-INF/manifest.xml). Mimetype, miniature et
membres non prévus ne bénéficient pas de cette exception.
Les limites, contrôles CRC/tailles, contiguïté et refus ZIP64
restent inchangés. Trois tests ciblés ajoutés.
Le contrôle XML et le lecteur ODS restent inchangés : le
classeur complet est encore bloqué par leurs allowlists.
Aucun fichier réel d'organisateur, aucune dépendance nouvelle,
fusion, activation, accès mail, scheduler ni dépense.


## LibreOffice ODS — manifeste des répertoires et balises vides

CI 48479732003 réussie. Génération locale d'un ODS fictif
LibreOffice 25.2.3.2 depuis les deux lignes de référence.
Le manifeste regroupe les sept répertoires Configurations2
sous un seul chemin Configurations2/ avec type
application/vnd.sun.xml.ui.configuration. Le gate XML
vérifie désormais le groupe exact des sept répertoires déjà
validés vides par ZIP, son unique déclaration et l'absence
de chemins individuels, incomplets ou non prévus.
Deux balises passives vides sont admises dans leur seul
contexte observé : office:scripts sous document-content,
table:named-expressions sous body/spreadsheet. Aucun attribut,
enfant, texte non blanc ni doublon. Aucune macro ni expression
nommée active autorisée. Deux méthodes de test couvrent les
formes positives et les contournements. Le profil ODS du
lecteur de cellules reste inchangé et strict : styles,
settings.xml, manifest.rdf, miniature, format 1.4 et données
typées affichées du véritable document restent à traiter.
CI à confirmer ; aucun accès mail, fusion, activation,
scheduler ou dépense.


## LibreOffice ODS — manifeste RDF passif

CI 48481239914 réussie. Inspection du fichier ODS synthétique
local : manifest.rdf contient cinq déclarations RDF, deux
types de composants, deux relations hasPart internes et le
type Document. Nouveau contrôle borné à 8192 octets, utilisant
d'abord le gate Expat existant puis ElementTree pour vérifier
les cinq triplets exacts, uniques, sans contenu supplémentaire.
Les deux composants doivent exister dans l'archive et le
manifeste ODF doit déclarer application/rdf+xml exactement.
Aucun moteur RDF, aucune résolution d'URI ni accès réseau.
DTD, entités, XML base, références externes, chemins relatifs
non autorisés, texte, déclarations supplémentaires ou répétées
restent refusés. Un test couvre la forme positive et les
variantes hostiles. Le lecteur ODS conserve son profil strict ;
settings.xml, miniature et styles restent à traiter.
CI à confirmer ; aucun accès mail, fusion, activation,
scheduler ou dépense.


## LibreOffice ODS — paramètres de configuration passifs

CI 48482554289 réussie. Lecture directe du settings.xml du
fichier synthétique local : ODF 1.4, deux groupes, quatre
coordonnées d'affichage, 37 paramètres par défaut et une
carte ScriptConfiguration contenant seulement le CodeName
Sheet1. Contrôle borné à 16384 octets, Expat avant analyse
structurale ; valeurs par défaut exactes, coordonnées bornées,
imprimante et configuration binaire vides. Carte limitée au
seul nom de code observé et liée au nom de l'unique feuille
réelle dans content.xml déjà contrôlé. Aucun paramètre
appliqué : AutoCalculate, UpdateFromTemplate et LinkUpdateMode
ne déclenchent ni calcul, ni chargement de modèle, ni accès
réseau ; aucun moteur bureautique/script n'est lancé. Pas
d'autre version, réglage, feuille supplémentaire ou code
dans ce profil. Test positif et variantes négatives. Le
lecteur ODS complet reste inchangé et strict ; miniature,
styles, cellules et compatibilité intégrale à traiter.
CI à confirmer ; aucun accès mail, fusion, activation,
scheduler ou dépense.


## LibreOffice ODS — miniature PNG ignorée

CI 48484909063 réussie. Inspection du fichier ODS synthétique
local : Thumbnails/thumbnail.png, 3417 octets, stocké,
417 x 461 pixels, profondeur 8, type indexé, 34 couleurs,
non entrelacé, blocs IHDR/PLTE/pHYs/IDAT/IEND, résolution
2835 pixels/mètre et filtre 0 sur chaque ligne. Nouveau gate
borné à 131072 octets et 512 x 512 pixels, chemin et type
MIME exacts, CRC de chaque bloc, palette, ordre des blocs,
inflation zlib bornée et complète, filtres et indices de
palette contrôlés. Aucun moteur d'image, rendu, fichier
temporaire ou OCR ; aucun pixel retourné. Métadonnées texte,
animation, bloc privé, données surnuméraires, variante de
filtre et autres images hors profil. Test positif, douze
variantes binaires négatives et contrôles de manifeste/ZIP.
Le contrôle ne démontre pas la correspondance visuelle de
la miniature aux cellules ni l'absence de texte privé dans
les pixels : elle n'est jamais une source de preuve ou de
publication. Le lecteur ODS complet reste strict et refuse
encore ces composants additionnels jusqu'à raccordement
explicite. CI à confirmer. Aucun accès mail, fusion,
activation, scheduler ou dépense.


## LibreOffice ODS — modèle exact des styles généraux

CI 48486572953 réussie. Nouvel ODS synthétique créé localement
avec LibreOffice 25.2.3.2 (profil temporaire, CSV de deux lignes
fictives programme.csv). Membre styles.xml original de 14583 octets,
SHA-256 3d48dc1e4a9e86d143df9582398e6e6326c2af3ca7e0eb4e44a730fe9078ec89,
archivé sous forme zlib/base64 dans tests/fixtures/ondes_mail_office.
Le gate reconnaît un modèle fermé, pas des styles arbitraires :
Expat avant analyse, 32768 octets, commentaires refusés,
namespaces drawing et loext limités à ce membre et empreinte
sémantique SHA-256 de l'arbre complet (noms étendus, attributs,
texte, tail et ordre des enfants). Seule la date canonique du
modèle d'impression Report, variable à l'export, est normalisée
vers 2000-01-01. Sa position et tous les autres paramètres sont
liés à l'empreinte. Aucun style n'est appliqué ni rendu.
Le profil minimal vide préexistant est conservé. Un test utilise
les véritables octets et vérifie aussi les modifications de
visibilité, taille de police, texte et date. Cette empreinte
dépend de la version, des polices et des préférences du producteur ;
elle ne constitue pas un lecteur générique de styles.
Les styles automatiques dans content.xml et leurs références
effectives doivent encore être contrôlés avant raccordement au
lecteur ODS. CI à confirmer. Aucun accès mail, fusion,
activation, scheduler ou dépense.


## LibreOffice ODS — graphe des styles automatiques

CI 48488184631 réussie. Lecture de content.xml original du
fichier synthétique local : 6399 octets, SHA-256
fec37d20f8c911f528ff50eb7d68bd08e8a41138141857829d01c006c3570e05.
Octets archivés en zlib/base64 pour test reproductible.
Pour ODF 1.4, contrôle du profil fermé des styles automatiques :
polices observées, définitions uniques, familles de styles,
largeurs/hauteurs strictement positives et bornées, feuille
visible, parent Default du modèle général authentifié par
empreinte, format de date ISO explicite et références de
chaque colonne, ligne et cellule. Pas de style externe,
arbitraire, masqué ou de référence non résolue. L'attribut
calcext:value-type est admis uniquement sur la cellule
ordinaire du chemin exact, pour string/date et en accord
avec office:value-type ; le reste de cette extension est
interdit. Les profils antérieurs ne bénéficient pas de
l'exception. Le test réutilise content.xml et styles.xml
originaux, avec 13 mutations et deux cas de styles généraux
absents/incomplets. Aucun changement du lecteur de cellules :
la concordance entre date stockée et affichée, les autres
composants ODS et le raccordement complet restent à valider.
Le profil ne couvre pas encore les styles personnalisés,
les répétitions ni les formats ODS de tarif/heure.
CI à confirmer. Aucun accès mail, fusion, activation,
scheduler ou dépense.


## LibreOffice ODS — raccordement du profil de cellules

CI 48490136832 réussie. Le lecteur ODS accepte le profil
ODF 1.4 uniquement après le gate ZIP/XML intégral sur les
mêmes octets. Adaptation du DOM frais : retrait des seuls
attributs de styles déjà validés, contrôle de la largeur
déclarée de chaque ligne, date native ISO canonique et
égalité stricte du texte affiché avant suppression du
libellé redondant. Réutilisation du lecteur commun pour
bornes, coordonnées, contrôles privés, provenance et
qualification. Pas de calcul ni interprétation de styles
arbitraires. Profil minimal 1.2/1.3 inchangé. Trois tests
sur archive reconstruite depuis content.xml et styles.xml
originaux : parité CSV, protocole worker synthétique,
séparation GO/PO, quatre divergences de dates, embargo,
refus des métadonnées générales non encore qualifiées.
Les composants auxiliaires déjà contrôlés restent autorisés
dans le profil 1.4 mais meta.xml reste refusé au lecteur.
L'archive reconstruite n'est pas le fichier ODS complet :
validation des métadonnées et des octets originaux encore
nécessaire. CI à confirmer. Aucun accès mail, fusion,
activation, scheduler ou dépense.


## LibreOffice ODS — métadonnées générales liées au contenu

CI 48491492563 du raccordement ODF 1.4 encore en cours lors
du lancement de ce correctif indépendant. Inspection des
fichiers synthétiques locaux programme.ods : meta.xml ne
contient que document-statistic (1 feuille, 10 cellules,
0 objet) et generator LibreOffice/25.2.3.2$Linux_X86_64
LibreOffice_project/520$Build-2. Nouveau gate 4096 octets,
Expat avant DOM, profil ODF 1.4 uniquement, deux éléments
exacts, statistiques liées au graphe de cellules validé et
identification exacte du producteur. Commentaires, données
personnelles, descriptions, métadonnées personnalisées,
références, compteurs incohérents et autres versions refusés.
Le lecteur accepte meta.xml uniquement après ce contrôle ;
les profils 1.2/1.3 restent inchangés. Nouveau test positif
sur archive reconstruite et 12 variantes négatives, ainsi
que refus du profil dans une archive 1.2. La CI du nouveau
commit reste à confirmer. Le fichier ODS intégral original
n'est pas encore intégré aux tests. Aucun accès mail,
fusion, activation, scheduler ou dépense.


## LibreOffice ODS — véritable export intégral

CI 48491492563 et 48492313014 réussies. Le fichier temporaire
antérieur n'étant plus accessible, nouvel export synthétique
natif du même CSV de référence par LibreOffice 25.2.3.2
520(Build:2), profil temporaire. 10753 octets, SHA-256
373edc0b0326efb846ed2fdd78a3787ad3b0acc8b5d77b0df9b06270c64e92c9.
Les empreintes des membres content.xml et styles.xml sont
identiques aux fixtures originales antérieures. Inspection
locale des valeurs et métadonnées : deux lignes fictives,
aucune information personnelle réelle. Conservation exacte
de l'archive complète en base64, quinze membres, sept
répertoires vides et six descripteurs signés. Quatre tests
sur les octets natifs : intégrité ZIP et empreintes des
membres, parité avec CSV (1 événement, 5 preuves), protocole
worker synthétique, refus PO. Aucun changement de garde
ni de lecteur, aucune nouvelle dépendance. CI à confirmer,
pas de certification de compatibilité universelle ou de
l'isolation réelle. Aucun accès mail, fusion, activation,
scheduler ou dépense.


## LibreOffice XLS BIFF8 — conteneur CFB observé

CI 48513190738 réussie (ODS complet). Génération locale
LibreOffice 25.2.3.2 MS Excel 97 du CSV fictif de référence.
Fichier 5632 octets, SHA-256
0cfbe59daa9dce6958ca348346e343725c4dcf72fdc5b5da671b0bd392fd55b6,
conservé exactement sous zlib/base64 dans les fixtures.
Version mineure CFB 0x003b, six entrées actives dont Workbook
et quatre flux auxiliaires CompObj/Ole/SummaryInformation/
DocumentSummaryInformation ; deux entrées vides normalisées.
Profil distinct du CFB minimal : topologie et métadonnées
de répertoire exactes, CLSID observé, tailles et empreintes
des quatre flux passifs exactes, allocation disjointe,
padding nul, au plus un secteur libre non nul correspondant
exactement au modèle de répertoire vide laissé par Calc.
Aucun flux auxiliaire n'est interprété ou retourné.
Le contrôle d'en-tête 0x003b seul ne certifie pas ce profil.
Deux tests sur les octets natifs : Workbook de 2003 octets
et empreinte 8ad1fc884a1dee73b9f6769e216863cba1b61822cfa12080e5bc63b2f32705c8,
mutations des métadonnées, chaînes, padding et secteur libre.
Le profil BIFF n'est pas modifié : les nouveaux enregistrements,
dont les dessins générés par Calc, restent refusés. Pas
d'extraction événementielle XLS complète à ce stade. CI à
confirmer ; aucun accès mail, fusion, activation, scheduler
ou dépense.


## LibreOffice XLS BIFF8 — marqueurs de configuration passifs

CI 48533297197 réussie. Lecture directe du fichier XLS
synthétique disponible localement, empreinte identique à la
fixture archivée (0cfbe59d...). Workbook 2003 octets :
premier record inconnu 0x00c1 à l'offset 26, puis 0x01c0,
0x01af, 0x0160 ; groupe de dessin 0x00eb à l'offset 1030 ;
0x0863 avant EOF global. La feuille contient notamment les
paramètres de calcul, impression et affichage ainsi que
0x0867. Nouveau contrôle des quinze valeurs binaires
exactes observées (5 globales, 10 feuille), avec contexte
et unicité par sous-flux. Aucun paramètre n'est appliqué.
Les identifiants déjà autorisés dans le profil global
historique ne sont pas élargis ; les nouveaux cas restent
strictement bornés. Test positif, altérations, doublons,
contexte erroné et maintien du refus des dessins/formules.
Le test CFB intégral attend désormais le refus actif BIFF :
le premier obstacle inconnu est levé, mais les dessins
0x00eb/0x00ec ne sont PAS admis. Le lecteur de cellules
reste inchangé ; ni extraction XLS intégrale ni certification
de production. CI à confirmer. Aucun accès mail, fusion,
activation, scheduler ou dépense.


## LibreOffice XLS BIFF8 — paire OfficeArt fermée

CI 48535423394 réussie. Extraction locale du fichier
synthétique archivé (SHA-256 0cfbe59d..., Workbook 2003
octets SHA-256 8ad1fc88...). Lecture des 108 records :
MSODRAWINGGROUP à 1030, 90 octets ; MSODRAWING à 1847,
80 octets. Aucun record OBJ dans cette fixture. La paire
de structures OfficeArt observée est admise uniquement
à l'identique, octet pour octet, une fois, dans leurs
sous-flux respectifs, avec une seule feuille déclarée.
Le groupe doit suivre le marqueur 01c1 exact et précéder
SST ; le dessin suit une cellule et précède WINDOW2.
Présence des deux éléments obligatoire ou absence des
deux. Aucun interpréteur de dessin, aucun rendu ni
extraction d'image. Les identifiants restent dans ACTIVE ;
exception limitée avant le refus général. OBJ, formules,
CONTINUE et autres dessins toujours refusés. Deux nouveaux
tests : mutation d'un bit dans chacun des 170 octets,
ruptures de liaison, ordre, doublons et feuille supplémentaire.
Le test CFB intégral attend désormais la réussite du
précontrôle BIFF (108 records, 1 feuille). Le lecteur de
cellules reste inchangé et refuse ces records ; aucune
compatibilité événementielle XLS complète n'est affirmée.
CI à confirmer. Aucun accès mail, fusion, activation,
scheduler ou dépense.


## LibreOffice XLS BIFF8 — paramètres passifs dans le lecteur

CI 48564345187 réussie, précontrôle complet de 108 records.
Lecture locale du flux Workbook de 2003 octets, empreinte
SHA-256 vérifiée 8ad1fc884a1dee73b9f6769e216863cba1b61822cfa12080e5bc63b2f32705c8.
Le lecteur reconnaît maintenant les paramètres de configuration,
d'impression, d'affichage et la paire OfficeArt déjà contrôlée,
uniquement pour le profil CFB mineur 0x003b et après validation
du conteneur et du flux sur les mêmes octets. Vérification
exacte des valeurs, du sous-flux et de l'unicité ; aucun
paramètre appliqué. Pas d'élargissement du profil historique.
Test sur les véritables enregistrements (altération de chaque
octet, doublons et longueur), test de non-régression du lecteur
historique. Les polices, XF, styles, ExtSST et géométries ROW/
COLINFO ne sont pas encore raccordés ; le lecteur refuse encore
le classeur intégral à la première police. CI à confirmer.
Aucun accès mail, fusion, activation, scheduler ou dépense.


## LibreOffice XLS BIFF8 — graphe des polices et styles

CI 48567064573 réussie. Décompression locale de la fixture
XLS archivée (5632 octets, SHA-256 0cfbe59d..., flux Workbook
2003 octets, SHA-256 8ad1fc88...). Inspection des 34 records
de style contigus : 4 FONT, 2 FORMAT, 22 XF et 6 STYLE.
Le lecteur du profil CFB mineur 0x003b contrôle la totalité
de cette séquence, octet pour octet et dans l'ordre, avant
toute lecture des cellules. Aucun moteur de style ni de
rendu. Les seules références XF admissibles pour des
cellules sont 15 (format 164 General) et 21 (format 165
yyyy\\-mm\\-dd) ; les autres restent des styles parents
non admissibles comme formats de cellule. Le normaliseur
commun interprète les valeurs natives, sans inférence
de devise ou de date à partir de texte ambigu.
Test sur les véritables 34 records : mutation de chaque
octet, échange de polices, rupture de la séquence, et
normalisation du RK original B2 en 2027-05-01. Le lecteur
minimal historique est inchangé. Le document complet
reste refusé à ExtSST (index des chaînes), avant les
géométries de colonnes et lignes. Ce profil exact ne
couvre pas les styles personnalisés. CI à confirmer.
Aucun accès mail, fusion, activation, scheduler ou dépense.


## LibreOffice XLS BIFF8 — index ExtSST relié aux chaînes

CI 48593093358 réussie. Décompression locale de la fixture
XLS archivée (SHA-256 0cfbe59d..., flux Workbook SHA-256
8ad1fc88...). SST à 1124, 93 octets de payload, neuf
références/neuf chaînes, ExtSST à 1221 (payload
0900700400000c000000 : intervalle 9, pointeur absolu
1136, relatif 12 au début du record SST, réservé nul).
Le lecteur mémorise les frontières des chaînes lors de
leur décodage borné et compare l'index à ces frontières :
intervalle 8..128, cardinalité exacte, offsets absolus
et relatifs correspondants, réservé nul. Aucun pointeur
n'est suivi. ExtSST unique et immédiatement après SST ;
les deux obligatoires pour le profil LibreOffice. Chaque
chaîne unique doit être référencée au moins une fois en
plus du contrôle du nombre total, afin de ne pas ignorer
une chaîne inutilisée. Le profil historique et le refus
de CONTINUE restent inchangés. Deux tests : octets natifs,
mutations et index multi-buckets synthétique. Le classeur
reste refusé aux records géométriques COLINFO/ROW.
CI à confirmer. Aucun accès mail, fusion, activation,
scheduler ou dépense.


## LibreOffice XLS BIFF8 — géométrie et tests intégraux

CI 48609769001 réussie. Inspection locale du fichier archivé :
SHA-256 0cfbe59daa9dce6958ca348346e343725c4dcf72fdc5b5da671b0bd392fd55b6,
Workbook 2003 octets SHA-256 8ad1fc884a1dee73b9f6769e216863cba1b61822cfa12080e5bc63b2f32705c8.
COLINFO offsets 1553..1633 : colonnes 0..4, plage terminale
5..256, XF 15, drapeaux et réservé nuls. ROW offsets 1667,
1687 : lignes 0/1, colonnes [0,5), hauteur 256, champs
réservés nuls, flags 0x000f0100. Contrat du profil LO :
plages ordonnées contiguës, dimensions positives bornées,
style général seul, aucune ligne/colonne masquée ou
groupée, plage terminale à partir de la première colonne
hors données, aucune expansion de ce marqueur. Lignes
déclarées cohérentes avec DIMENSIONS et coordonnées
physiques, contrôle de couverture intégrale par ligne.
Le profil minimal reste inchangé. Deux nouvelles méthodes
de tests géométriques avec mutations sur les octets CFB
originaux, contrôle de couverture, chaîne inutilisée.
Les trois anciens tests d'étapes attendent désormais
10 cellules extraites. Deux tests intégraux supplémentaires
sur le XLS original archivé : parité CSV (1 événement,
5 preuves de champs), protocole worker synthétique et
séparation GO/PO. CI à confirmer : aucun résultat de
lecture intégrale affirmé avant exécution. Le profil reste
étroit, sans répétitions, colonnes masquées, styles
personnalisés ni cellules clairsemées dans une ligne.
Aucun accès mail, fusion, activation, scheduler ou dépense.


## Audit de compatibilité — programmations à plusieurs dates

CI 48613349479 réussie : le véritable XLS de référence
passe également la parité événementielle/provenance et le
protocole worker synthétique. Les quatre formats ont un
échantillon positif ; aucune compatibilité universelle.
L'audit producteur conserve son scénario référence et ajoute
un scénario fixe « programme » par application : deux dates,
lieux distincts, horaires et tarifs explicites, affiche
multi-artistes GO, âge PO et doublon strict. Deux événements
uniques, trois origines de lignes, 24 preuves GO / 27 PO.
La parité porte sur les événements et les coordonnées,
pas seulement sur le nombre de candidats. Trois tests :
matrice synthétique quatre formats x deux applications,
mauvaise application et scénario erroné, changement de date
et perte de provenance du doublon, agrégation simulée des
échecs producteurs. Aucun élargissement des lecteurs.
Commande manuelle sans installation ni données réelles :
python -m scripts.ondes_mail_spreadsheet_office_audit --scenario programme
L'audit tente les six couples producteur/format pour chaque
application, avec rapport agrégé et exit non nul si incomplet.
Il n'a pas encore été exécuté sur les producteurs réels de
ce nouveau scénario ; la CI des tests synthétiques reste
à confirmer. Aucun accès mail, fusion, activation,
scheduler ou dépense.


## Audit programme — génération réelle et deux XLS natifs

CI 48622637100 du scénario programme encore en cours au
moment de ce commit. Les générateurs locaux déjà installés
openpyxl 3.1.5, XlsxWriter 3.2.9 et LibreOffice 25.2.3.2
ont produit les douze fichiers fictifs GO/PO (CSV, deux
XLSX Python, XLSX/ODS/XLS LibreOffice). Vérification CRC
locale des huit archives ZIP et dimensions 4x7 / 4x8 des
six XLSX. Impossible de cloner le dépôt localement (DNS
github.com inaccessible) : audit du lecteur non exécuté
localement. Deux véritables exports XLS sont archivés,
sans réécriture, 6144 octets chacun : empreintes complètes
dans le README des fixtures. Inspection CFB : les quatre
flux auxiliaires et le secteur libre ont les empreintes
déjà autorisées ; Workbook 2438/2541 octets, 18/21 chaînes distinctes, 25/29 références, trois dates
RK, 28/32 cellules. Test des événements, provenance,
formats natifs, worker et séparation des applications.
Les dix autres exports n'ont pas encore été intégrés
aux tests producteurs de ce scénario. Aucun lecteur
modifié, aucune dépendance installée. CI à confirmer.
Aucun accès mail, fusion, activation, scheduler ou dépense.


## Audit programme — XLS natifs validés, XLSX openpyxl ajoutés

CI 48622637100 et 48624672726 réussies : scénarios enrichis
synthétiques et deux véritables exports XLS (2 événements
et 24/27 preuves GO/PO). Les exports openpyxl 3.1.5 du
cycle précédent ont été retrouvés dans le répertoire
temporaire. Contrôle CRC, lecture seule des cellules et
inspection des métadonnées : valeurs fictives attendues,
auteur logiciel openpyxl. Deux archives natives intactes
concaténées puis compressées zlib pour stockage compact ;
les tests découpent les octets et vérifient chaque SHA-256
avant extraction. 5047 et 5104 octets, 28 et 32 cellules,
9 membres ZIP par archive. Deux méthodes supplémentaires :
intégrité, parité événementielle/provenance, worker
synthétique, refus de l'application opposée. Aucun lecteur
modifié ni dépendance installée. CI à confirmer ; les
exports XlsxWriter et LibreOffice XLSX/ODS enrichis
restent à intégrer. Aucun accès mail, fusion, activation,
scheduler ou dépense.


## Audit programme — XLSX XlsxWriter natifs

CI 48629966355 openpyxl en cours au dernier contrôle avant
ce commit. Les deux exports XlsxWriter 3.2.9 précédemment
générés sont toujours disponibles localement. CRC ZIP,
10 membres chacun, vérification des 4x7 et 4x8 valeurs par
openpyxl en lecture seule, créateur et dernier auteur vides.
Archives originales concaténées et compressées, empreintes
SHA-256 et longueurs individuelles vérifiées par les tests.
Deux nouvelles méthodes : intégrité, table de chaînes
partagées, lecture typée et parité des événements et preuves
(2 événements, 24/27 preuves attendus), protocole worker
synthétique et refus application opposée. Aucun lecteur
modifié, aucune dépendance installée. Les tests du lecteur
n'ont pas été exécutés localement ; CI à confirmer. Les
exports LibreOffice XLSX/ODS enrichis restent à intégrer.
Aucun accès mail, fusion, activation, scheduler ou dépense.


## Audit programme — XLSX LibreOffice natifs

CI 48629966355 et 48631386647 réussies : openpyxl et
XlsxWriter, deux applications. Huit scénarios sur douze
validés avant ce commit (CSV, XLS, openpyxl, XlsxWriter).
Les fichiers temporaires précédents ne sont plus présents
dans le conteneur. Nouveaux exports XLSX et ODS des mêmes
CSV fixes avec LibreOffice 25.2.3.2 520(Build:2), profils
temporaires, sans installation. CRC vérifiés pour les
quatre archives, métadonnées inspectées, aucune donnée
personnelle réelle. XLSX 5862/5935 octets, 10 membres,
28/32 cellules, trois dates natives chacune, valeurs
vérifiées localement par openpyxl en lecture seule.
Deux XLSX originaux archivés intacts, empreintes et
longueurs individuelles vérifiées en CI. Deux nouvelles
méthodes pour la parité, coordonnées et valeurs des dates
natives, worker et séparation GO/PO. Aucun lecteur
modifié. Les deux ODS (11803/12592 octets) ont été générés,
mais pas encore intégrés. CI à confirmer ; aucun résultat
du lecteur local affirmé. Aucun accès mail, fusion,
activation, scheduler ou dépense.


## Audit programme — XLSX LibreOffice validés, ODS XML natifs

CI 48661089555 réussie (10/12 scénarios complets).
Les fichiers temporaires antérieurs n'étant plus présents,
les deux ODS ont été régénérés localement avec LibreOffice
25.2.3.2, sans installation : tailles 11803/12592 octets,
CRC corrects, 15 composants chacun, 28/32 cellules, 0
objets, trois dates natives chacune. Les six XML natifs
content/meta/settings sont archivés sans modification,
empreintes dans le test et le README des fixtures.
Deux méthodes obligatoires réutilisent ces XML dans une
enveloppe synthétique avec styles de référence et
manifeste minimal : lecture des dates, parité, provenance,
worker synthétique, refus de l'autre application,
métadonnées incohérentes. Elles ne valident pas les
archives natives intégrales. Un test optionnel, activé
uniquement via ONDES_TEST_NATIVE_ODS=1, génère les deux
archives intégrales et exécute la parité, avec LibreOffice
25.2.3.2 déjà installé. Ni les tests obligatoires ni le
test optionnel n'ont été exécutés localement sur le
lecteur du dépôt. CI à confirmer. Aucun lecteur modifié,
aucune dépendance installée. Les archives ODS natives
complètes restent à valider. Aucun accès mail, fusion,
activation, scheduler ou dépense.


## ODS programme — correction de l'héritage date de colonne

CI 48669623841 : 4718 tests, quatre échecs (deux méthodes
avec sous-tests GO/PO), quatre ignorés. Diagnostic unique
initial spreadsheet_xml_automatic_styles. Reproduction
locale avec LibreOffice 25.2.3.2 : les six XML content,
meta, settings des deux classeurs ont exactement les
SHA-256 archivés. Cause : colonne B avec
table:default-cell-style-name="ce1" (style ISO date N49),
titre B1 avec table:style-name="Default", trois dates
sans style explicite, hérité de la colonne. Le précédent
profil exigeait Default sur chaque colonne et une date
explicitement stylée dans chaque cellule.
Le garde valide désormais les styles de colonne contre
le graphe fermé déjà contrôlé ; le style explicite de
cellule prime, le type date exige un style ISO connu, le
type texte exige Default. Aucune autre famille, aucun
format arbitraire, aucune visibilité masquée ni répétition
admise. La largeur logique des lignes doit correspondre
aux colonnes physiques. Le lecteur retire les attributs
uniquement après précontrôle et vérifie le type effectif
avant normalisation ; accord texte affiché/date stockée
inchangé. Un nouveau test de mutations sur XML natifs
(six incohérences, style inconnu, override texte/
date) et équivalence de style explicite. Les fichiers
ODS complets ont été régénérés mais non archivés dans ce
commit ; le test optionnel reste non exécuté sur le
lecteur réel. CI à confirmer. Aucun accès mail, fusion,
activation, scheduler ou dépense.


## ODS programme — archives intégrales natives archivées

CI 48707671925 réussie : correction héritage des styles,
parité XML reconstruite et mutations validées. Deux
exports natifs régénérés localement le 11 décembre avec
LibreOffice 25.2.3.2 520(Build:2), sans installation.
11803/12592 octets, 15 membres et CRC corrects ; six XML
aux empreintes identiques aux fixtures précédentes.
PNG indexés 371x461 et 381x461, palette 34 entrées,
cinq blocs IHDR/PLTE/pHYs/IDAT/IEND et filtres zéro.
Clonage local toujours bloqué (DNS github.com).
Les deux archives intégrales intactes sont maintenant
stockées ensemble en base64/zlib. Les six segments
transférés ont été vérifiés par comparaison de leurs
empreintes Git locales et distantes ; l'empreinte du
blob final a également été vérifiée avant commit.
Deux nouvelles méthodes obligatoires : SHA-256 des
archives et des XML/PNG, ZIP, gates, coordonnées et
dates, parité avec CSV, protocole worker synthétique,
refus de l'autre application. Le test optionnel de
régénération reste indépendant. CI à confirmer ; aucun
résultat du lecteur local affirmé. Aucun lecteur
modifié, aucune dépendance installée. Aucun accès mail,
fusion, activation, scheduler ou dépense.


## Audit trimestre — scénario de volume à la limite CSV

CI 48714911077 des archives natives ODS encore en cours
au premier contrôle. Nouveau scénario fixe « trimestre »
du 3 avril au 23 juin 2027, sans source externe :
18 événements uniques, deux doublons exacts, 20 lignes
de données et une ligne de titres par application, soit
la limite actuelle CSV. 8 colonnes GO (adresse explicite
en plus du programme) et 9 PO (réservation explicite),
trois salles et communes fictives, tarifs, horaires,
artistes multiples GO et âges PO. Attendus : 180 preuves
GO / 200 PO, aucune publication ni mutation autorisée.
Trois méthodes de test couvrent les quatre formats
synthétiques et le protocole worker, les valeurs
indépendamment du baseline, les coordonnées des deux
doublons, les tarifs, la réservation, la séparation
des applications, la perte d'origine, la contradiction
de tarif et le refus CSV de la 21e ligne de données.
Commande d'audit producteur (générateurs locaux déjà
installés uniquement) :
python -m scripts.ondes_mail_spreadsheet_office_audit --scenario trimestre
Les nouveaux exports producteurs réels n'ont pas encore
été exécutés. Aucun changement de limite ou de lecteur,
aucune dépendance installée. Les tableurs au-delà de
cette taille doivent faire l'objet d'une campagne séparée ;
le scénario n'établit pas une capacité universelle.
CI à confirmer. Aucun accès mail, fusion, activation,
scheduler ou dépense.


## Classeur multifeuilles — contrôle global de confidentialité

CI 48714911077 réussie : 12/12 scénarios enrichis complets
validés. CI trimestre 48715676432 en cours au contrôle.
Revue du code : les trois lecteurs contrôlaient les
textes cellule par cellule et feuille par feuille, mais
pas les expressions réparties à la frontière de feuilles.
Ajout d'un contrôle commun de tous les textes physiques
dans l'ordre des feuilles déclarées, avec budget cumulé
100000 caractères séparateurs compris, y compris les
références répétées à des chaînes partagées. Ce contrôle
sert uniquement à rejeter, sans héritage de champs entre
feuilles. Les gardes unitaires sont conservés ; la
vérification globale remplace les scans isolés de feuilles.
Les textes restent transitoires, aucun contenu n'est
ajouté aux diagnostics. Tests synthétiques XLSX/ODS/XLS :
restrictions, confidentialité enfant, téléphone et
report traversant une frontière de feuilles, mode
découverte et changements, limite de texte développé,
parité des origines physiques sur deux feuilles GO/PO.
Les profils natifs multifeuilles ne sont pas certifiés.
Aucune augmentation de limite ni dépendance ; CI à
confirmer. Aucun accès mail, fusion, activation,
scheduler ou dépense.


## Contrôle multifeuilles — correction de l'échantillon SST

CI 48715676432 réussie : scénario trimestre synthétique
GO/PO sur les quatre formats, 18 événements et 180/200
preuves. CI 48716811313 : 4727 tests, un échec et quatre
ignorés. L'unique échec est le test du budget de texte
développé : fixture(shared=...) ajoute déjà la racine
<sst>, le test lui fournissait une deuxième racine,
d'où le refus xlsx_string avant le contrôle attendu.
Correction de l'échantillon, aucun changement des
lecteurs ni des limites. Test positif à 31 caractères
(4 références de 7 caractères, 3 séparateurs), refus
à 30, contrôle des quatre valeurs physiques, et même
cas BIFF8 avec quatre références d'une chaîne unique
et total SST déclaré égal à quatre. Les tests de
confidentialité et provenance interfeuilles précédents
n'ont pas échoué. Les nouveaux tests restent à valider
en CI. Aucun accès mail, fusion, activation, scheduler
ou dépense.


## Contrôle multifeuilles — séparation des budgets de test

CI 48718300907 : 4727 tests, un échec et quatre ignorés.
L'échantillon SST est désormais syntaxiquement correct.
Le test positif à 31 échouait car le budget historique
de décodage compte aussi le nom de feuille et le texte
SST stocké, puis chaque référence résolue (XLSX et XLS).
Ne pas augmenter ni neutraliser ce garde. Nouvel
échantillon : 32 références à une chaîne de 7 caractères,
224 caractères physiques et 31 séparateurs, soit 255.
Budget de décodage attendu : 240 XLSX (nom Fixture A,
9 caractères) / 239 XLS (nom Fixture0, 8 caractères).
Le budget de test 254 laisse donc passer le décodage
mais doit refuser le scan global ; 255 doit accepter
les 32 cellules. Un mock wraps, sans remplacer le
comportement, prouve que guard_workbook est appelé
dans le cas refusé. Test unitaire direct précédent
conservé. Aucun lecteur ni limite réelle modifié.
CI à confirmer ; aucun résultat local du dépôt
affirmé. Aucun accès mail, fusion, activation,
scheduler ou dépense.
