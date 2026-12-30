# Classeur synthétique produit par openpyxl 3.1.5

Fichier source : openpyxl-3.1.5-go.xlsx.b64 (archive XLSX originale encodée en Base64, sans réécriture).
Taille décodée : 4940 octets.
SHA-256 : 3bc0301b91a858602f90f444a779a0c691221ce4a1c354fabbcdea0fd585df0f

Données exclusivement fictives ; aucun mail ou fichier tiers, aucune identité réelle.
Génération locale avec Python et openpyxl 3.1.5 :

```python
import datetime
import openpyxl

w = openpyxl.Workbook()
w.properties.creator = "ONDES synthetic fixture"
w.properties.created = datetime.datetime(2026, 1, 1)
w.properties.modified = datetime.datetime(2026, 1, 1)
for row in [
    ["Type", "Date", "Groupe", "Salle", "Ville"],
    ["Concert", "2027-05-01", "Fixture Alpha", "Salle A", "Ville A"],
]:
    w.active.append(row)
w.save("fixture.xlsx")
w.close()
```

Les horodatages ZIP et la propriété modified peuvent varier à la régénération ;
le test porte sur les octets archivés et leur empreinte, pas sur une reproduction
bit à bit par une autre version d'openpyxl. Le test utilise uniquement la
bibliothèque standard et les lecteurs du dépôt. Aucune certification de sandbox
ou de document réel n'est déduite de ce cas.


## Classeur synthétique produit par XlsxWriter 3.2.9

Fichier source : xlsxwriter-3.2.9-go.xlsx.b64.
Taille décodée : 5385 octets.
SHA-256 : 96f9fb5a9d96ce9c822606b10a6d27c22a6bcbea1728d63470adbd96a51f771d

Génération locale avec les mêmes deux lignes fictives que la fixture
openpyxl, cette fois avec table de chaînes partagées native.

```python
import datetime
import xlsxwriter

with xlsxwriter.Workbook("fixture.xlsx") as book:
    book.set_properties({"author":"ONDES synthetic fixture",
                         "created":datetime.datetime(2026,1,1)})
    sheet=book.add_worksheet()
    for i,row in enumerate([
        ["Type","Date","Groupe","Salle","Ville"],
        ["Concert","2027-05-01","Fixture Alpha","Salle A","Ville A"],
    ]):
        sheet.write_row(i,0,row)
```

Dix membres ZIP, aucun fichier tiers ou mail. Les octets sont conservés
sans réécriture. Parité, intégrité, protocole worker synthétique et refus
PO à vérifier en CI.


## Classeur synthétique produit par LibreOffice 25.2.3.2

Fichier source : libreoffice-25.2.3.2-go.xlsx.b64.
Taille décodée : 5678 octets.
SHA-256 : a22b6e50ad1572b060152b87f870aae383ae26e533381d0b3387537f4ffd1124

Dix membres ZIP avec descripteurs signés, chaînes partagées et
date native B2 de valeur 46508. Génération locale depuis un CSV
UTF-8 contenant exactement les deux lignes :

```csv
Type,Date,Groupe,Salle,Ville
Concert,2027-05-01,Fixture Alpha,Salle A,Ville A
```

Export headless avec profil temporaire distinct et filtre XLSX.
Les métadonnées et horodatages peuvent varier selon le logiciel,
sa version et sa configuration. L'archive est conservée sans
réécriture ; aucun fichier tiers ou mail. Les quatre tests
vérifient son intégrité, sa parité avec le CSV, le protocole
worker synthétique et le refus PO. Validation CI à confirmer.


## Classeur ODS synthétique intégral LibreOffice 25.2.3.2

Fichier : libreoffice-25.2.3.2-go.ods.b64
Taille décodée : 10753 octets.
SHA-256 : 373edc0b0326efb846ed2fdd78a3787ad3b0acc8b5d77b0df9b06270c64e92c9

Nouvel export natif effectué avec LibreOffice 25.2.3.2
520(Build:2), profil temporaire distinct et commande headless
--convert-to ods sur le CSV UTF-8 fixe de deux lignes :

```csv
Type,Date,Groupe,Salle,Ville
Concert,2027-05-01,Fixture Alpha,Salle A,Ville A
```

L'ancien fichier temporaire complet n'était plus accessible.
Ce nouvel export est conservé sans réécriture ; les empreintes
content.xml et styles.xml correspondent exactement aux deux
fichiers archivés précédemment. 15 membres ZIP, 7 répertoires
vides, 6 membres deflate à descripteur signé, miniature PNG
stockée et mimetype initial stocké. Les métadonnées ne
contiennent que le producteur et les compteurs, et la feuille
ne contient que les 10 valeurs fictives attendues. Quatre
tests contrôlent intégrité, parité avec CSV, protocole worker
synthétique et refus PO. Validation CI à confirmer.


### Programmations XLS natives (LibreOffice 25.2.3.2)

Deux fichiers intacts, compressés zlib puis encodés base64
pour les tests. Export local de SCENARIOS["programme"] de
ondes_mail_spreadsheet_office_audit, CSV UTF-8 fixe, profil
LibreOffice temporaire distinct, headless --convert-to xls.
- programme-go : 6144 octets, SHA-256 2b0ef49883cf651895751e2935e78260bd2a110ffc885991264b42d12a0cb4b9
- programme-po : 6144 octets, SHA-256 47a62759fb4b8c40e7ba9f7f8a5820ef467ddd97ec1a26862c18d20455085a2c

Quatre lignes chacune, 7/8 colonnes, trois dates natives,
doublon exact. Aucun mail ni donnée réelle. Tests de parité
intégrale et worker synthétique ; résultat CI à confirmer.


### Programmations XLSX natives (openpyxl 3.1.5)

Les deux archives natives intactes sont concaténées dans
l'ordre GO puis PO, compressées ensemble avec zlib niveau 9
et encodées base64, sans réécriture des archives ZIP.
Fichier openpyxl-3.1.5-programmes-go-po.xlsx.zlib.b64.
Découpage vérifié : 10151 octets décompressés.
- GO : offset 0, 5047 octets, SHA-256 6174ceb44812a280a26182a4692447ec4e87ded0a474213da9f6f90f9960e1d8
- PO : offset 5047, 5104 octets, SHA-256 d1ea90c3f5ca46cb3ddc5a69fea7553afdf608b38a09bcb3aa25ed40ebf13251

Générés le 10 décembre 2026 à partir des programmations
fictives fixes. Inspection locale CRC, neuf membres chacun,
valeurs de 4x7 et 4x8 cellules lues avec openpyxl en mode
lecture seule, auteur logiciel openpyxl, aucune donnée
personnelle réelle. Tests de parité du lecteur et du
worker synthétique, CI à confirmer.


### Programmations XLSX natives (XlsxWriter 3.2.9)

Fichier xlsxwriter-3.2.9-programmes-go-po.xlsx.zlib.b64 :
archives ZIP d'origine concaténées GO puis PO, zlib niveau 9,
base64. Total décompressé 11081 octets.
- GO : offset 0, 5509 octets, SHA-256 326d695b02b555f5c1475154ed967040e64c9d1601e5f906d73bcdfacb2f4ae1
- PO : offset 5509, 5572 octets, SHA-256 27e628c565226e2e9df0d89786fc9a5ee7b66544d9102e7cf2ea0e028682794e

Exports locaux existants du 10 décembre 2026 ; 10 membres ZIP
par archive, CRC vérifiés, cellules lues avec openpyxl en
lecture seule conformes aux programmations fictives, auteur
et dernier auteur vides. Tables de chaînes partagées natives.
Tests de parité complète et worker synthétique, CI à confirmer.


### Programmations XLSX natives (LibreOffice 25.2.3.2)

Nouveaux exports natifs des CSV fixes du scénario programme,
les anciens fichiers temporaires n'étant plus disponibles.
Fichier libreoffice-25.2.3.2-programmes-go-po.xlsx.zlib.b64 :
archives originales concaténées GO puis PO, zlib niveau 9,
base64, 11797 octets décompressés.
- GO : offset 0, 5862 octets, SHA-256 0d107931a7c2421619323fd1de1a16a389b351878aebf28755e29c0aa30e0563
- PO : offset 5862, 5935 octets, SHA-256 760ee1e68a2236b8d4e6089000e2467f38d30987934fcc36869d3d60b04db435
CRC et dix membres ZIP chacun vérifiés localement.
Lecture seule openpyxl : 4x7 / 4x8 valeurs attendues,
trois dates natives chacun ; créateur, dernier auteur,
description, sujet et titre vides. CI à confirmer.


### Programmations ODS : XML natifs, enveloppe synthétique

Exports LibreOffice 25.2.3.2 520(Build:2), CSV fixes du
scénario programme, profils locaux temporaires. Archives
générées : GO 11803 octets SHA-256
bbcbfc5ec64b0c0e3998653f0ad819ba21f3b0f7f8c3c392908af2e2ab416173 ;
PO 12592 octets SHA-256
0741458941d7ede800d9bf63ce92baba997d1c3ad93439540178e1bbe275a8c9.
CRC, 15 membres, métadonnées 28/32 cellules, 0 objets et
trois dates natives chacun vérifiés localement. Pas de
données réelles. Le fichier
libreoffice-25.2.3.2-programmes-ods-xml.zlib.b64 contient
les six XML extraits sans réécriture, dans l'ordre GO puis
PO, content/meta/settings : 9180/627/4731/9881/627/4731
octets, total 29777. SHA-256 global
f6d49b1a50ff10f5029534a3f2b40092868a72a64718a387f72244002a3c70c3.
Empreintes individuelles dans le test dédié. L'enveloppe
est reconstruite avec styles de référence et manifeste
synthétique : ce ne sont PAS les fichiers natifs complets.
Test optionnel de génération native via ONDES_TEST_NATIVE_ODS=1
si LibreOffice est déjà installé, aucune installation.


### Programmations ODS natives complètes (LibreOffice 25.2.3.2)

Archives régénérées le 11 décembre 2026 à partir des deux
CSV fixes du scénario programme, avec profils temporaires.
Fichier libreoffice-25.2.3.2-programmes-go-po.ods.zlib.b64 :
concaténation GO puis PO, zlib niveau 9, base64.
- GO : offset 0, 11803 octets, SHA-256 3db350696f3e98b9d9d4a37f1c0f945f73d1039453500019168a16e2e4b31038
- PO : offset 11803, 12592 octets, SHA-256 40dc1294f9b646ed867e2b5c545bde94884feeeb497edf43a77180e67fc03b78
24395 octets décompressés ; SHA-256 du base64 sans
retours à la ligne :
9b62874f9fcf9927241a5dbe5fd9a53bc899c55d9cda163246a4f1bb03f94b1b.
Git blob vérifié sur les octets formatés :
4b7b0df423a3e6b766f6c26c1dd1ff9d83544f22.
Les six XML content/meta/settings ont exactement les
empreintes déjà archivées. Les styles XML ont une date
d'export volatile. ZIP : 15 membres, CRC corrects, six
descripteurs signés, sept répertoires vides ; PNG indexés
371x461 et 381x461, cinq blocs et filtres 0. Tests complets
obligatoires sans LibreOffice : intégrité, gates, dates,
parité, worker synthétique et séparation GO/PO.


### Programmations trimestrielles XLSX natives (openpyxl 3.1.5)

Archives générées localement à partir des 21 lignes fixes de
`QUARTERLY` (en-tête inclus), 8 colonnes GO / 9 PO, dates ISO
textuelles, auteur ONDES synthetic fixture. Relecture openpyxl
en mode lecture seule : toutes les valeurs correspondent exactement
aux lignes sources ; CRC ZIP vérifiés localement.
Fichier openpyxl-3.1.5-trimestre-go-po.xlsx.zlib.b64 : deux
archives originales concaténées GO puis PO, zlib niveau 9, base64.
- GO : offset 0, 5758 octets, SHA-256 62c80c1da9e832dfdf24655d5e733959cdcbe2ee180cfb35720121134c2d5f37
- PO : offset 5758, 5921 octets, SHA-256 e139476243c6f559991d75c3cc0d9c74c50909968b22a1ce6636634d474e2c52

Total décompressé 11679 octets ; base64 sans espaces 8944 caractères,
SHA-256 72f42fd58a92dd03f52bf1ce1782a1a5fdcd260cc8f7121269de69808e64ebd4.
Git blob contrôlé ad8ae7f045b4fd7080908ff822f69c06e7550351.
Tests obligatoires sans openpyxl : parité complète des valeurs et
provenances, 18 événements uniques, 180/200 preuves, protocole worker,
refus de l'autre application. CI à confirmer. Aucune modification
de lecteur, limite, dépendance ou activation. Les autres producteurs
trimestriels restent à traiter.


### Programmations trimestrielles XLSX natives (XlsxWriter 3.2.9)

Deux exports produits localement par XlsxWriter à partir des
lignes fixes QUARTERLY déjà archivées pour openpyxl (21 lignes
en-tête inclus, 8 colonnes GO / 9 PO). Auteur ONDES synthetic
fixture, date de création fixe 2026-01-01. Relecture indépendante
openpyxl 3.1.5 : égalité de toutes les valeurs sources.
Dix membres ZIP par archive, CRC vérifiés, table de chaînes
partagées native. Aucune donnée tierce.
Fichier xlsxwriter-3.2.9-trimestre-go-po.xlsx.zlib.b64 :
archives intactes concaténées GO puis PO, zlib niveau 9, base64.
- GO : offset 0, 6160 octets, SHA-256 a262f29d7a035790b669c416a00c9e2ecb9d65c7250df7a16b9160327044f70e
- PO : offset 6160, 6293 octets, SHA-256 7e9eb74b11f8b6ec8e45a32f93f6fad9411fd8cb6c5e1e182d2e1600dd8eb9d9

Total décompressé 12453 octets ; base64 sans retour à la ligne
9480 caractères, SHA-256 f69b54d7478c7d64d6ac2883543413025fa1831f77a00495e7d5c51b61496920.
Git blob contrôlé eb037da3b059db0d0cc7e32d6dc9fbff77d7f4f8.
CI openpyxl 48724163086 : 4729 tests, aucun échec, 4 ignorés.
Deux tests obligatoires XlsxWriter : parité intégrale avec CSV,
18 événements / 180 ou 200 preuves, provenance physique, worker
et refus de l'autre application. Nouvelle CI à confirmer.
Aucune modification de lecteur, limite, dépendance ou production.


### Programmations trimestrielles XLSX natives (LibreOffice 25.2.3.2)

Exports headless de CSV UTF-8 fixes du scénario QUARTERLY,
avec profils temporaires distincts. Relecture indépendante
openpyxl 3.1.5 : 21 lignes, 8/9 colonnes, 20 dates natives
par document, valeurs strictement égales aux sources après
normalisation ISO des dates. CRC vérifiés, dix membres ZIP,
chaînes partagées. Aucune donnée tierce.
Fichier libreoffice-25.2.3.2-trimestre-go-po.xlsx.zlib.b64 :
archives originales concaténées GO puis PO, zlib 9, base64.
- GO : offset 0, 6597 octets, SHA-256 5216ffaeaf08efe787b48d63b8dd7e2ab7e4f01bfa802d5e3dc63994888a6eff
- PO : offset 6597, 6758 octets, SHA-256 23e6998e8f8c4e5e5ae68b3f4771459ffcf29f9d53c5d60a2db70659b88eab4b
Total décompressé 13355 octets ; base64 sans retour à la ligne
10996 caractères, SHA-256 f6a3ee9cc9e4632d81007c04ab2cebf6666506a82438af908156b248f21039ba.
Git blob contrôlé ffeb8a3614dce93af7bc43876c90581b5038bd60.
CI XlsxWriter 48728064893 : 4731 tests, zéro échec, 4 ignorés.
Deux tests obligatoires LibreOffice XLSX : intégrité, dates
numériques et typées, parité complète CSV et provenance,
18 événements / 180 ou 200 preuves, worker et refus croisé.
CI à confirmer. Aucune modification de lecteur, limite,
dépendance ou production. ODS et XLS restent à traiter.


### Programmations trimestrielles ODS natives : découverte d'un profil PNG

Exports locaux LibreOffice 25.2.3.2 des CSV trimestriels fixes.
CRC corrects, 15 membres ZIP chacun, 168/189 cellules déclarées,
20 dates natives par document, empreinte canonique des styles
conforme au profil déjà autorisé. Aucun mail ni fichier tiers.
- GO : 16003 octets, SHA-256 0174b17bffc541f40977a59aea634fef005c3df2975b9ef202be9af7c2c81137
- PO : 17993 octets, SHA-256 5082309a9140a785225af5ba2a7d1a33337394c7c86006fa00f37eba76f89621
Les archives restent locales, non figées dans Git à ce stade.
Miniature GO : 371x461, un IDAT de 7981 octets.
Miniature PO : 381x461, deux IDAT de 8192 et 1681 octets.
Même PNG indexé, non entrelacé, filtres 0, un seul flux zlib.
Le garde précédent rejetait le second IDAT par construction.
Support borné de 1 à 16 IDAT contigus (blocs intermédiaires
8192, dernier 1..8192 en mode segmenté), CRC par bloc, mêmes
limites globales, aucun nouveau type de bloc, un seul flux,
contrôles pixels/palette et décompression inchangés.
Test obligatoire de segmentation et mutations de refus.
Test natif optionnel complet via ONDES_TEST_NATIVE_ODS=1
avec LibreOffice déjà installé ; aucune installation ni
exécution sur document externe. CI et parité des archives
natives complètes encore à confirmer ; pas de certification
d'isolation, pas de publication ni activation.


### XML trimestriels ODS authentiques, enveloppe synthétique

Archives originales locales GO et PO décrites ci-dessus : empreintes
SHA-256 et CRC de nouveau vérifiés. Les six membres XML sont maintenant
figés sans réécriture dans
libreoffice-25.2.3.2-trimestre-ods-xml.zlib.b64 :
content/meta/settings GO puis PO, tailles
27423/628/4731/30145/628/4731, total 68286 octets,
SHA-256 d7a6da97f1ad24cdb336a6f53c5d84e1de2b88be11e238d0696ad45bfa263d54.
Base64 6220 caractères, SHA-256
f098b5b8fbc7c369d8a0c4103d4d52d7900fc08c44b24c6794570fa7409573e1.
Blob Git vérifié 69f163271cca20c0d08637bbac1c31e0d0935869.
Les tests reconstruisent une enveloppe synthétique avec les styles
authentiques de référence déjà archivés, sans miniature native.
Deux tests obligatoires : toutes les coordonnées et valeurs, dates,
parité intégrale CSV, worker, refus croisé, compteur meta falsifié.
Ce n'est PAS l'archive ODS native complète. Le test générateur natif
optionnel reste distinct. CI à confirmer. Les archives complètes
restent locales, à archiver séparément ; aucune modification des
lecteurs, limites, dépendances, schedulers ou production.


### Programmations trimestrielles XLS natives (LibreOffice 25.2.3.2)

Export des deux CSV fixes QUARTERLY avec le filtre MS Excel 97,
profils temporaires. Relecture locale par Calc (conversion en
XLSX dans un répertoire séparé), puis openpyxl lecture seule :
21 lignes, 8/9 colonnes, 20 dates natives par document, égalité
de toutes les valeurs après normalisation ISO. Aucun fichier
tiers ; les XLS originaux ne sont pas modifiés.
Fichier libreoffice-25.2.3.2-trimestre-go-po.xls.zlib.b64 :
concaténation originale GO puis PO, zlib 9, base64.
- GO : offset 0, 8704 octets, SHA-256 51ce8efa00e325258e1490847ce9b312eb2a3718c1daaeb8a01e7f968c64d67e
- PO : offset 8704, 9216 octets, SHA-256 2057e63cea75ae66beff9ab2fdf927c48e3d0ad9bf19c4be8b100b864a0b1bbe
17920 octets décompressés ; base64 3884 caractères, SHA-256
3f2b1f4502fb1976007e865b1f304684f5cb0268e3f4057d3d32eb5ae47d8935.
Git blob contrôlé b2801256f6837dc41609f5de5ab65b655f1d95e9.
Deux tests obligatoires : CFB/BIFF, valeurs et coordonnées,
dates typées, parité CSV, 18 événements / 180 ou 200 preuves,
worker et refus croisé. CI à confirmer.
Choix de traiter XLS en parallèle des ODS : les deux archives
ODS complètes sont intactes localement mais leur transfert par
le connecteur est plus volumineux et reste à réaliser. Aucune
validation ODS intégrale déduite des XML synthétiques.
Aucune modification de lecteur, limite, dépendance ou production.


### Archive ODS trimestrielle complète GO et profil CFB mixte

CI 48733450317 : 4737 tests, 5 ignorés, zéro échec. Les XML
trimestriels sont validés mais ne certifient pas les archives.
Le fichier GO original est désormais figé en entier dans
libreoffice-25.2.3.2-trimestre-go.ods.zlib.b64 :
16003 octets, SHA-256 0174b17bffc541f40977a59aea634fef005c3df2975b9ef202be9af7c2c81137 ;
base64 19212 caractères, SHA-256
9dbe532f94bef14affc15a5f3882db540e93025eecb149296d3ce01771df30ea ;
blob Git 3a76130c302119cf96b1582ff8ecf468ced6a017.
Transfert segmenté puis reconstruction à l'identique. Deux tests
obligatoires de bout en bout, sans LibreOffice installé. PO complet
reste à transférer ; sa validation intégrale n'est pas revendiquée.

CI XLS 48734042009 : 2 erreurs CFB et 2 échecs worker,
causés par la même restriction Workbook < 4096. Les originaux
contiennent des Workbooks de 4870 (GO) et 5227 (PO) octets en
FAT régulière, et un mini-stream de 512 octets contenant uniquement
les quatre flux auxiliaires exacts déjà autorisés, mini-FAT d'un
secteur. Le correctif prend en charge ce seul profil mixte,
conserve la vérification des empreintes, padding, chaînes disjointes,
secteurs orphelins et limites existantes. Le profil minimal non-Calc
continue à refuser tout mini-stockage pour Workbook régulier.
Empreintes et comptes BIFF des Workbooks inscrits dans les tests ;
8 mutations par archive couvrent collisions FAT/mini-FAT, taille
et intégrité des flux. CI du correctif à confirmer. Aucune
activation de production ni changement de scheduler.


### Archive ODS trimestrielle complète PO (nouvel export intact)

CI 48736157284 : 4742 tests, 5 ignorés, zéro échec. GO ODS
complet, XLS natifs GO/PO et mutations CFB mixtes validés.
Export PO régénéré le 11 décembre 2026 avec LibreOffice
25.2.3.2 (520 Build 2) à partir des 21 lignes fixes du
classeur openpyxl trimestriel, CSV UTF-8 et profil temporaire.
Nouvelle archive originale non modifiée ; son empreinte diffère
de celle du premier export local. Les trois membres content.xml,
meta.xml et settings.xml ont exactement les empreintes des XML
PO déjà archivés. CRC ZIP et 189 valeurs (dates ISO comprises)
comparés localement au CSV : conformes.
Fichier libreoffice-25.2.3.2-trimestre-po.ods.zlib.b64 :
17993 octets, SHA-256
585e756f80f3a399b65ad4ad28e07f6972a9fb2671953a7602c5cc4c0011d0b3 ;
base64 21760 caractères, SHA-256
049177ec3ab490540d1330a74bce8dce6bfa1584482011ac3e0b0e3f61a54612 ;
blob Git 53a1be272a0363c4cf60169d2b82c5a322add070.
Transfert en quatre segments de 5440 caractères vérifiés,
reconstitution à l'identique. Miniature 381x461, 10077 octets,
SHA-256 1800c2c5993b488696a7f2d8c1d24a7d2f291df1335c944f25391043119529b5,
IDAT de 8192 puis 1681 octets. Les deux tests obligatoires
des archives complètes couvrent désormais GO et PO, avec
contrôle explicite de la segmentation PNG PO, parité CSV,
provenance, confidentialité et refus croisé. CI à confirmer.
Aucune modification de lecteur, limite, dépendance, workflow,
scheduler ni production.


### Extension de capacité — recherche CSV et matrices synthétiques

CI 48753944464 : 4742 tests, 5 ignorés, zéro échec. La matrice
trimestrielle native complète est validée (12/12).
Nouvelle limite de recherche CSV : 81 lignes physiques, soit
80 annonces explicites et l'en-tête. Le défaut de read_rows
reste 21 pour la recherche de corrections CSV ; HTML, taille
des pièces, budgets texte/cellules, événements, preuves et
qualification catalogue ne sont pas modifiés.
Deux scénarios fixes de 2027 : semestre janvier-juin, 40 annonces
dont 36 uniques ; année janvier-décembre, 80 annonces dont 72
uniques. Deux doublons physiques par trimestre, sans extrapolation
d'une source réelle. Attendus GO 360/720 preuves ; PO 400/800.
Quatre tests obligatoires : parité synthétique CSV/XLSX/ODS/XLS
et worker (16 cas), coordonnées de la dernière ligne, refus
atomique du dépassement et des anomalies tardives, budget CSV
de corrections inchangé. Le XLS synthétique utilise un SST
compact avec comptage exact des références ; pas de CONTINUE.
CI à confirmer ; les nouveaux exports natifs et la qualification
au-delà de 40 claims restent à auditer. Aucun changement de
workflow, dépendance, scheduler ou production.

CI 48766830758 : les quatre nouveaux tests de capacité, dont
les 16 sous-scénarios synthétiques, sont passés. Un ancien test
CSVCommonTests.test_csv_limits_not_relaxed conservait le seuil
21 annonces de découverte : remplacé par vérification explicite
80 acceptées / 81 refusées, 79 doublons et coordonnées 2..81.
Les contrôles de structure existants sont conservés. Aucun
changement de lecteur pour ce correctif de test.


### Campagne de capacité native reproductible

CI 48779507079 : 4746 tests, 5 ignorés, zéro échec.
L'extension CSV et les 16 sous-scénarios synthétiques sont validés.
Commande locale (dépôt à la révision de la PR) :
    python -m scripts.ondes_mail_spreadsheet_capacity_audit
Cette campagne opt-in génère 24 cas (4 CSV et 20 classeurs natifs)
à partir des scénarios fixes semestre/année. Versions de référence
openpyxl 3.1.5, XlsxWriter 3.2.9, LibreOffice 25.2.3.2 dans PATH.
Aucune installation automatique. Les versions absentes ou différentes
sont signalées et rendent la campagne incomplète. Chaque archive
est contrôlée par parité CSV, valeurs/coordonnées, typage des dates
natives Calc, worker agrégé et refus de l'autre application.
Rapport JSON avec SHA-256, tailles, résultats et diagnostics fixes,
code retour non nul si un cas manque. Fichiers temporaires supprimés.
Les tests obligatoires vérifient le protocole sans lancer de logiciel
externe ; ils ne sont pas un résultat de la campagne native. Les
20 classeurs locaux existent mais leur lecture ONDES n'est pas encore
confirmée. Pas de workflow supplémentaire, de scheduler ni de
dépendance de production. Aucun accès à de vraies pièces jointes.


### Capacité XLS native — quatre archives intactes

CI 48781874560 : 4750 tests, 5 ignorés, zéro échec. Le protocole
d'audit de capacité est validé, pas encore la campagne complète.
Les quatre classeurs locaux LibreOffice 25.2.3.2 sont figés sans
réécriture, dans l'ordre semestre GO/PO puis année GO/PO :
11264/11776/16384/17920 octets, total 57344. Les empreintes
SHA-256 individuelles et celles des flux Workbook sont inscrites
dans tests/test_ondes_mail_native_capacity_libreoffice_xls.py.
Le conteneur XZ de transport (stdlib lzma, aucune dépendance)
est réservé à cette fixture : 4904 caractères base64, SHA-256
9840c192de5da519d3515a00387066c340f7d6d8ca4b76521d80a9d2b4edb1b4 ;
blob Git 0ea06b6390ac0e3f19190bd3ed959eb8a717b5c9.
Contrôle local des quatre flux : 7510/8147/12790/13987 octets,
468/510/828/910 enregistrements, aucun CONTINUE, mini-stockage
auxiliaire de 512 octets et un secteur mini-FAT pour chaque fichier.
Deux tests obligatoires : intégrité CFB/BIFF et audit de bout en
bout (cellules, dates, événements, provenance, worker, refus
croisé). CI à confirmer. Les 16 autres classeurs de capacité
restent à valider. Aucun nouveau format de pièce jointe admis,
aucune modification de lecteur ni installation dans les CI.

### Correction des blocs de lignes XLS de Calc

Audit local utilisateur du 11 décembre 2026, pack SHA-256
8a7a1e22386651764a50349a2ee3180bf32747eb19ffe627f7e44fc4ae31571f :
20/24 correspondances, 16/20 natifs. Les 12 XLSX, 4 ODS et 4 CSV
sont matched, sans publication. Quatre XLS held à typed_cells :
xls_lo_row. CI 48784423926 : intégrité binaire des quatre XLS
réussie, quatre sous-tests de bout en bout échouent au même stade.
Inspection des originaux : DIMENSIONS 41 ou 81 lignes ; Calc
alterne 32 ROW puis toutes leurs cellules, et 9 ou 17 ROW finales
après le(s) bloc(s) complet(s). Aucun changement de métadonnée
ROW, CFB, styles, dates, limites ou liste de records BIFF.
Le nouveau contrôle LORowBlocks exige un bloc complet de 32 ROW
(ou le reste déclaré par DIMENSIONS), puis la consommation de
chaque coordonnée exactement une fois avant le bloc suivant.
Conserve lo_row et lo_geometry_complete et le refus de coordonnées
hors limites, masquage, chevauchement et cellules manquantes.
Deux tests supplémentaires couvrent tailles 2..250 et transitions
invalides. Les quatre fixtures natives existantes restent intactes
et testées. CI corrective à confirmer. Aucune activation.

### Validation locale de capacité et qualification étendue

Rapport fourni par l'utilisateur après fast-forward bd59c619 :
pack SHA-256 8a7a1e22386651764a50349a2ee3180bf32747eb19ffe627f7e44fc4ae31571f,
24/24 scénarios matched, 20/20 archives natives matched ; les quatre
XLS précédemment held sont complets. productionWrites=0,
publicationAllowed=false, sandboxCertified=false. Rapport local,
pas une certification du sandbox ni une archive de CI. CI du
correctif XLS encore en cours au moment de ce relevé.
Qualification de découverte sur preuves scellées : plafond 80
événements uniques ; corrections maintenues à 40. Aucun autre
plafond ni règle éditoriale changé. Trois tests obligatoires :
années GO/PO sur quatre formats synthétiques (72 événements,
720/800 preuves), rejeu/idempotence/absence d'écriture et confidentialité ;
bornes 80/81 et 40/41 sur XLSX ; échec du 72e diagnostic sans
résultat partiel puis reprise de la qualification. CI à confirmer.

CI 48803704109 : 4754 tests, 5 ignorés, zéro échec ; les quatre
XLS natifs de capacité sont confirmés. CI 48804738790 : 4757 tests,
5 ignorés, quatre erreurs de sous-test PO dues à une clé de test
erronée (outings au lieu de sorties). Les assertions status=simulated
et diagnosed=72 qui précèdent cette erreur passent dans les quatre
formats. Correction des assertions sur le dictionnaire de routage
entier : concerts=72/festivals=0 et sorties=72/lieux=0. Aucun changement
du code de qualification ni de ses limites. CI corrective à confirmer.


### Préflight réel des tableurs isolés (opt-in)

CI 48815102116 : 4757 tests, 5 ignorés, zéro échec ; qualification
annuelle GO/PO et limites 80/81 et 40/41 validées. Préflight distinct :
    python3 -m scripts.ondes_mail_spreadsheet_preflight
Exécuter sur le futur hôte Linux non-root dédié, avec Bubblewrap
et la copie complète du dépôt de la PR (fixtures tests incluses).
Aucune installation ou lecture de pièces jointes réelles. Après
le probe d'isolation, 16 modes (8 découvertes annuelles synthétiques,
8 recherches de reports) et 6 archives natives figées (XLSX/ODS
trimestriels, XLS annuels). Deux lectures isolées comparées au contrat
canonique de chaque fixture ; chaque mode est aussi testé avec
mauvaise application, mauvaise finalité et document malformé.
92 lancements de worker au total, hors probe. Rapport agrégé sans
contenu ni empreinte de document, code non nul si un contrôle échoue.
Le préflight PDF/OCR existant reste indépendant. Tests unitaires
du protocole avec lanceur simulé, aucun résultat d'isolation réelle
à ce stade. Environnement actuel root sans /usr/bin/bwrap, bloquant.
Un succès sur un hôte d'essai ne certifie pas l'hôte de production.
Aucune dépendance, aucun workflow/scheduler supplémentaire.

### Préflight hôte consolidé

CI 48872486361 : 4761 tests, 5 ignorés, zéro échec. Les quatre
nouveaux tests du protocole de préflight tableurs sont validés
(lanceur simulé, pas de certification réelle).
Le rapport host-preflight passe en v2 : nativeChecks.spreadsheets
est requis pour local_checks_passed. Sans --native : null.
Avec --native : false si Bubblewrap ou profil Linux non-root
indisponible, si le probe échoue ou si la campagne est incomplète.
Validation stricte des 16 modes, 6 archives et 92 contrôles
booléens attendus, sans contenu ni empreinte. Les tests de
dépendances, de stockage, PDF/OCR et DKIM restent requis. Tous
les drapeaux de disponibilité production restent false.
Exécuter seulement sur l'hôte dédié avec un répertoire scratch
privé existant : python3 -m scripts.ondes_mail_host_preflight
--scratch-root /chemin/prive --native (sur une seule ligne).
Deux tests additionnels : rapports incohérents/incomplets et
refus du lancement tableurs sous root. CI corrective à confirmer.
Aucun lancement natif réel effectué ici, aucune activation.


### Candidat lecteur maintenu — audit différentiel uniquement

CI 48941485492 : 4763 tests, 5 ignorés, zéro échec. Préflight
hôte v2 confirmé. Candidat python-calamine 0.10.0 (PyPI, publié
le 27 novembre 2026, statut beta, provenance des distributions ;
https://pypi.org/project/python-calamine/0.10.0/). API de lecture :
https://github.com/dimastbk/python-calamine ; conserver coordonnées
avec skip_empty_area=False. Choix d'un second lecteur commun XLS,
XLSX, ODS ; aucune extension de la liste des formats admis.
Audit facultatif : python -m scripts.ondes_mail_calamine_audit
sur un hôte d'essai hors ligne avec le candidat préalablement
vérifié et installé. Douze cas : six annuels synthétiques et six
archives natives figées. Validation ONDES et parité avant lecture
candidate ; concordance stricte des coordonnées, valeurs et types
texte/date (datetime minuit seulement). Pas de normalisation des
écarts, pas de repli, pas de valeurs dans le rapport. Tests CI
simulés, candidat non installé dans l'environnement courant.
Aucun ajout aux dépendances de production, aucun changement de
worker, aucun élargissement de sécurité. Version, distribution,
dépendances transitives et isolation réelle à qualifier avant
toute intégration opérationnelle. CI à confirmer.


### Validation Calamine Windows et extension géométrique

CI 48947099103 : 4768 tests, 5 ignorés, zéro échec. Rapport local
fourni par l'utilisateur après fast-forward a392af53 : installation
réussie du wheel python_calamine-0.10.0-cp312-cp312-win_amd64.
Audit dépôt 12/12 (6222 cellules, 648 claims, 6840 preuves).
Audit archive de capacité 20/20 (10370 cellules, 1080 claims,
11400 preuves), fixturePackVerified=true. Total 32 exécutions,
16592 comparaisons de cellules ; certains fichiers sont communs
aux deux campagnes (XLS annuels), pas 32 archives uniques.
Aucune divergence, productionWrites=0, publicationAllowed=false,
sandboxCertified=false. Qualification Windows uniquement.

Nouveau audit facultatif : python -m scripts.ondes_mail_calamine_geometry_audit
Sept cas fixes : positions clairsemées XLSX/ODS/XLS, ordre multifeuilles
XLSX/ODS/XLS et ancre fusionnée XLSX. Comparaison exacte des coordonnées
occupées et de l'ordre des feuilles. Les cellules vides sont exclues de
cette comparaison : Calamine ne certifie ni l'identité des records
vides ni la topologie des fusions. ONDES conserve ces contrôles.
Trois tests CI avec candidat simulé. Exécution réelle à confirmer.
Aucune dépendance de production, aucun changement de worker.

Correction de la référence géométrique XLSX multifeuilles : le
constructeur fixture() déclare volontairement sheet2 avant sheet1
(dans workbook.xml, IDs second puis first). La référence indépendante
doit donc être Beta puis Alpha, contrairement aux noms des membres ZIP.
Le nouveau test lie explicitement l'ordre à workbook.xml et refuse
l'ordre inversé. Aucun changement de lecteur, ni de règle d'acceptation.
CI 48948852191 encore en cours lors de la revue. CI corrective à confirmer.


### Cycle tableurs → qualification catalogue (fixtures uniquement)

CI 48949052933 : 4772 tests, 5 ignorés, zéro échec. Géométrie
Calamine simulée validée ; 7 cas avec bibliothèque réelle à faire.
Nouveau module ondes_mail_spreadsheet_cycle : plan explicite
de 1 à 5 UID distincts et modes, sous le verrou local existant.
Préflight et enveloppes avant écritures ; preuve scellée, rejeu,
qualification avec worker_bound=True obligatoire à chaque étape.
Compteurs agrégés par moteur, aucun contenu, aucune admission,
aucune modification de catalogue. En cas d'interruption le registre
privé idempotent permet de relancer le plan sans doublon de preuves.
Le collecteur ordinaire n'admet toujours pas les tableurs ; ce cycle
ne modifie ni ne contourne ses quarantaines et ne prétend pas avoir
un reçu de collecte. Aucun accès IMAP, ni scheduler, ni Publisher.
Cinq tests obligatoires (lanceur simulé), CI à confirmer.


### Sélection automatique sur reçus synthétiques

CI 48987475082 : 4777 tests, 5 ignorés, zéro échec. Cycle
tableurs explicite validé en simulation. Nouveau module
ondes_mail_spreadsheet_admission : page bornée de cinq reçus
retenus, de l'époque courante, en quarantaine unsupported_attachment.
Lecture seulement ; contrôle du HMAC du message, enveloppe stricte,
suppression des réponses automatiques, contrôle conjoint sujet/corps/nom.
Deux rapports worker validés (découverte/corrections) : exactement
un mode review et refus opposé compatible ; ambiguïté ou autre
refus = aucun job. Erreur de lancement ou modification de source =
page held sans curseur. Recontrôle des reçus et empreintes en fin.
Le plan interne est transitoire, le rapport externe agrégé. Aucun
changement de quarantaine, aucune écriture de preuve, ni admission
réelle ni autorisation de publication. Pagination explicite non
persistante ; raccordement du plan à la qualification sous le même
verrou reste à faire. Cinq tests CI simulés. CI à confirmer.

CI 49027639043 : 4782 tests, 5 ignorés, 1 échec ; les cinq
nouveaux tests de sélection passent. Échec intermittent de l'audit
Calamine simulé (8/12, 4 archives ZIP synthétiques candidate_held).
Cause probable : génération répétée avec horodatages ZIP différents.
Les deux tests de comparaison par octets utilisent désormais la
même liste de fixtures pour construire les doublures et lancer l'audit.
Pas de changement des lecteurs ou du contrat.

Cycle de balayage synthétique ondes_mail_spreadsheet_sweep :
initialisation explicite, curseur HMAC lié au compte et à UIDVALIDITY,
sélection et qualification sous verrou commun, avance uniquement
après succès de la page et revérification des reçus et empreintes.
Rotation à zéro en fin de page, reprise après interruption par les
preuves idempotentes, nouvelle époque réinitialise le curseur.
Quatre tests avec worker simulé. Pas de scheduler ni d'admission
réelle ; aucun changement de quarantaine, aucune écriture catalogue.
CI à confirmer. Ce balayage revisite les pages, ne garantit pas une
couverture stable si le stock de reçus change ou expire.

CI 49077093643 : 4786 tests, 5 ignorés, un échec au changement
d'époque du balayage. Calamine stabilisé, trois autres tests du
balayage passent. Les preuves existantes sont identifiées par message
et mode, mais scellent aussi UIDVALIDITY/UID : conflit voulu par défaut.
Renouvellement expérimental explicite seulement pour le balayage :
reçu courant retenu et exact, dernière occurrence, époque enregistrée,
reconstruction complète de l'ancienne preuve avec worker, nouvelle
preuve scellée, même identifiant et expiration. Ancien rejeu refusé.
Pas de relâchement du comportement par défaut, pas de prolongation
de rétention, compteur refreshedBatches séparé. Nouveau test négatif.
CI corrective à confirmer.

### Confirmation spontanée d'une édition existante

Nouveau prototype indépendant ondes_mail_festival_confirmation :
cas anonymisé inspiré d'un communiqué réel, sujet Confirmation +
nom, phrase explicite de confirmation de notre édition dans un
paragraphe mentionnant notre festival et le site. Date et jour de
semaine vérifiés, une seule date, comparaison privée du nom, de la
commune (St/Saint), de l'année et du suffixe d'édition explicite.
Concordance, date/édition divergente, identité non résolue ou ambiguë.
Image optionnelle seulement inventoriée/signature : aucun OCR, aucune
salle ou programmation inférée, aucun enregistrement de données
réelles. Rejet des transferts, restrictions, annulations, ambiguïtés,
autre application. Quatre tests, CI à confirmer. Ce prototype ne
change ni la collecte, ni le Publisher, ni les règles éditoriales.

### Concordance géométrique de l'affiche avec le mail

Module expérimental ondes_mail_festival_poster_confirmation. Seul
le lecteur raster isolé existant est appelé, sans lecteur de secours.
Enveloppe et texte d'origine validés avant lecture. Segments OCR
alignés, confiance >=85 pour chaque champ. Date et commune explicites
comparées au mail ; code postal seulement signalé pour revue.
PAF, prévente et sur place distincts ; heures explicitement libellées
seulement. Prix et heures ne sont pas confrontés au catalogue à ce
stade. Conflits et ambiguïtés bloquent ; absence de lecture ne vaut
pas concordance. Aucun logo, salle ou programmation inféré. Cinq tests
avec géométrie synthétique ; aucune image réelle dans Git, CI à confirmer.

### Reconnaissance prudente des artistes sur affiche

Module ondes_mail_poster_artist_review : activé seulement sur demande
explicite avec snapshots, après concordance date/commune et édition
unique. Segment complet exact d'un nom déjà présent, ou champ Artiste(s)
explicitement libellé ; aucun fragment, recherche floue, logo ou nom
inféré. Réutilisation du NameIndex et de ses règles de révocation,
homonymie et admission. Compteurs de noms lus/non lus, propositions
supplémentaires et identités acceptées séparés ; collisions d'alias
comptées sans doubler une identité. Aucune identité créée, aucune
programmation remplacée ; ni complétude, ni publication autorisées.
Cinq tests synthétiques avec index réel, CI à confirmer.

CI 49081963245 : 4801 tests, 5 ignorés, zéro échec ; rapprochement
musical et géométrie d'affiche validés en simulation.

### Comparaison des informations pratiques du catalogue

Nouveau module ondes_mail_poster_practical_review. Le catalogue
actuel porte des prix en texte libre et ne dispose pas de champs
horaires/code postal systématiques. Analyse intégrale du prix seulement
pour une journée, clauses explicites prévente, sur place, PAF,
avec éventuelle gratuité enfant séparée ; les autres formes, dates,
pass, frais et réductions non pris en charge restent non comparables.
Les champs optionnels explicites postalCode, liveTime, doorsTime sont
comparés seulement s'ils existent et sont valides ; pas d'inférence
à partir des notes, coordonnées, département ni de l'autre horaire.
Concordance date/commune et édition unique requises. Compteurs et
statuts seulement ; conflits bloquent, données absentes ne sont pas
des divergences. Aucun changement de schéma du catalogue ni d'écriture.
Cinq tests synthétiques ; CI à confirmer.

### Premier profil de référence visuelle (fixtures uniquement)

Module ondes_mail_logo_reference : silhouettes binaires explicites,
provenant uniquement de régions synthétiques. Canonicalisation exacte
par retrait des marges et réduction d'un facteur entier commun, sans
rotation, déformation, approximation ni modèle entraîné. Manifestes
HMAC versionnés, liés au périmètre Grosses Ondes, au nom et à l'identité
musicale existante ; références obsolètes conservées comme bloqueurs
de collision. Concordance d'édition et artiste déjà dans le programme
requis ; formes ambiguës, inconnues, révoquées ou hors programmation
ne donnent aucun indice accepté. Compteurs uniquement ; aucun logo
réel stocké ni droit d'usage attesté. Cinq tests synthétiques.
Cette étape ne découpe pas encore les affiches et ne certifie pas la
reconnaissance visuelle réelle ; intégration isolée à concevoir.

### Encyclopédie musicale : registre visuel commun

Les CI 49083224009 et 49083695985 sont vertes. Nouveau module
scripts/music_visual_encyclopedia.py, indépendant du collecteur de mails :
registre annexe privé d'observations de P154 (commonsMedia) par identité
musicale admise Wikidata ou réciproque. Contrôle du QID, du nom, du type,
des liens P434, du NameIndex, de la révision et de la date. Variantes
multiples, absence de logo autorisée, références retirées conservées
séparément. Les noms de fichiers ne sont pas des chemins ni des URLs.
Aucun octet image, droit d'analyse ou d'affichage, ni validation visuelle
n'est déduit de Wikidata. Aucun changement des admissions, des moteurs
ni du planificateur. Cinq tests hors ligne ; CI à confirmer. Prochaines
étapes : vérification des métadonnées Commons et alimentation bornée
par les réponses Wikidata déjà obtenues dans le cycle existant.

### Qualification Commons (métadonnées seulement)

Nouveau module music_commons_logo_metadata : réponse imageinfo v2
strictement liée à une référence P154 active et à une identité encore
admise. Fichier original Commons, titre exact, pas de redirection,
dimensions/poids/type bornés, SHA-1 déclaré et date de version,
révision Wikidata conservée. Licence CC0/BY/BY-SA reconnue seulement
comme déclaration à examiner ; restrictions et métadonnées manquantes
restent en revue. Les champs auteur/crédit/permission HTML ne sont
ni rendus ni conservés ; aucune autorisation d'analyse ou d'affichage
n'est accordée. SVG signalé pour traitement séparé. Aucun réseau ni
image réelle, cinq tests synthétiques. CI à confirmer.

CI 49087310895 : 4821 tests, 5 ignorés, zéro échec ; 20 GPS.

### Inventaire visuel hors ligne

Module music_visual_inventory : lot de dix entités au plus, déjà
obtenues et authentifiées par le futur appelant, sans nouvelle requête.
Dénominateur explicite : enregistrements musicaux admis, admissions
liées à un QID et identités QID non ambiguës encore éligibles. Les
observations fraîches (moins de 30 jours, seuil provisoire), périmées,
non observées et inactives sont séparées. Comptage des associations et
fichiers distincts, collisions de fichiers signalées, pas de fusion.
Valeur P154 inconnue (somevalue) désormais bloquée plutôt que traitée
comme une absence de logo. Les erreurs individuelles conservent la
preuve précédente ; aucune écriture du registre ni requête réseau.
Cinq tests synthétiques ; CI à confirmer. Ce module ne mesure pas
encore la couverture réelle de production et n'est pas raccordé au
cycle autonome.

CI 49089449261 : 4826 tests, 5 ignorés, zéro échec ; 20 GPS.

### Réutilisation du transcript Wikidata ciblé

Nouveau music_targeted_visual_replay : enveloppe hors ligne du rejeu
protégé existant, cible recalculée par le planificateur et séquence de
requêtes intégralement vérifiée avant tout enrichissement visuel.
La réponse wbgetentities déjà capturée est réutilisée uniquement après
une proposition d'admission musicale validée. Le résultat musical et
le délai de service sont retournés intacts ; l'échec visuel est séparé.
La requête historique labels|aliases|claims ne demande pas explicitement
info. Si lastrevid manque, état revision_unavailable, aucun numéro
inventé et aucune observation écrite. Pas de modification des paramètres
réseau, du scheduler, des transactions ou de la production. Cinq tests
avec le véritable rejeu et données fictives ; CI à confirmer.

### Option de révision Wikidata ciblée

Option include_revision explicite et désactivée par défaut, au niveau
du parcours ciblé : props labels|aliases|claims|info, mêmes trois
requêtes, même budget, même admission. Le rejeu exige le même profil
que la collecte ; aucune substitution silencieuse des transcripts.
Deux tests additionnels. Aucun changement de requête dans les workflows
actuels ; pas d'activation, de collecte réelle ni de persistance.

### Socle de stockage privé visuel

Nouveau music_visual_storage : chemin fixe dans le dépôt privé
GrossesOndes (automation/concerts/intake/music-visual-encyclopedia.json).
Réutilisation des protections du stockage musical : origine attendue,
HEAD et origin/main épinglés, historique complet, arbre propre, blob
ordinaire borné, contenu du checkout identique au blob, absence de
liens symboliques. Initialisation explicite seulement, lecture par
défaut ; une mémoire supprimée ne peut pas être recréée. Écriture locale
atomique de l'état vide seulement, aucun commit/push automatique.
Cinq tests Git locaux synthétiques. Le stockage des transitions
validées et le raccordement au verrou autonome restent à développer.
Aucun dépôt privé réel n'a été initialisé.
