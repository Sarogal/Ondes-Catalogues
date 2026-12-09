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
