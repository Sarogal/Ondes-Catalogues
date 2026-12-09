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
