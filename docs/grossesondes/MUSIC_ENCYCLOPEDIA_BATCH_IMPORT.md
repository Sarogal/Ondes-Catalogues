# Grosses Ondes — amorçage d'encyclopédie musicale (recherche privée)

## Contrat et état

`automation/concerts/festival_music_encyclopedia.py` est une étape **hors réseau**, distincte de l'encyclopédie Concerts (`artist_encyclopedia.py`).

Elle prend en entrée (1) une encyclopédie Concerts privée déjà construite, (2) le catalogue Festivals public, (3) facultativement un lot JSON de résultats SPARQL Wikidata, et produit **uniquement un document privé de pistes**. Ne jamais ajouter ce fichier au catalogue public ou l'utiliser comme preuve de concert.

- Chaque entrée Festival conserve un identifiant déterministe de *nom observé*, des variantes, la provenance par festival et les dates d'observation. Ce n'est **pas** un identifiant de groupe authentifié.
- Un rapprochement exact avec un artiste Concerts donne un tableau `possibleConcertArtistIds` : jamais une fusion automatique, même avec un nom unique.
- Les disparitions de programmation archivent le nom mais ne suppriment pas la mémoire.
- Les QID Wikidata, MBID, URLs et genres importés restent des hypothèses externes. Un même QID avec deux MBID produit `identifierConflict=true`. La base n'attribue **aucun** genre, site officiel ou concert vérifié.
- La commande ne réalise **aucune requête réseau**, ne modifie aucun registre d'approbations et ne raccorde aucun Publisher.

## Amorçage local ou dans le runner privé

```bash
python automation/concerts/festival_music_encyclopedia.py \
  --encyclopedia /chemin/prive/artist-encyclopedia.json \
  --festivals docs/grossesondes/festivals.json \
  --out /chemin/prive/festival-wikidata-research.json
```

L'option `--wikidata-batch /chemin/prive/wdqs-batch.json` ajoute progressivement des candidats, sans effacer ceux déjà présents. Le répertoire de sortie doit rester **privé** et être atomiquement persisté par un pipeline à définir et tester séparément.

## Exemple de lot Wikidata SPARQL (lecture différée)

Requête conceptuelle limitée à 500 lignes, parmi les entités pourvues d'un identifiant d'artiste MusicBrainz P434. La qualification éditoriale en métal/rock/punk intervient **plus tard** ; ne pas filtrer définitivement des artistes uniquement sur P136. Ne pas traiter les genres comme des preuves officielles.

```sparql
SELECT ?item ?itemLabel ?mbid ?genreLabel ?officialWebsite WHERE {
  ?item wdt:P434 ?mbid ;
        wdt:P31 ?kind ;
        rdfs:label ?itemLabel .
  VALUES ?kind { wd:Q215380 wd:Q5 }
  FILTER(LANG(?itemLabel) = "en")
  OPTIONAL { ?item wdt:P136 ?genre .
             ?genre rdfs:label ?genreLabel .
             FILTER(LANG(?genreLabel) = "en") }
  OPTIONAL { ?item wdt:P856 ?officialWebsite }
}
ORDER BY ?item
LIMIT 500
```

L'appel SPARQL doit utiliser un `User-Agent` identifiant l'application, une politique de délai, un budget d'exécution et le traitement de 429/5xx. Pour augmenter réellement la couverture, choisir des tranches **non recouvrantes** et reprendre au dernier identifiant effectivement ingéré, plutôt qu'exécuter indéfiniment la première page ou lancer des milliers de requêtes individuelles. Conserver la date du lot, les statistiques d'import, la licence et les éventuels retards d'index. Le présent module ingère les résultats JSON, il ne réalise pas ce téléchargement.

Lorsque des volumes très importants sont nécessaires, étudier en priorité un export officiel Wikidata CC0 traité *en streaming* et des extractions sélectives. Les dumps complets ne doivent pas être téléchargés à chaque cycle GitHub Actions.

## Licences et limites

- **Wikidata** : données structurées CC0 ; les pages web externes et images référencées ne deviennent pas CC0. Sources : https://www.wikidata.org/wiki/Wikidata:Database_download et https://www.wikidata.org/wiki/Wikidata:Data_access
- **MusicBrainz** : distinguer les données centrales CC0 des données supplémentaires CC BY-NC-SA et des paquets de réplication. Respecter les quotas de l'API ; privilégier les exports officiels pour un volume significatif. Sources : https://musicbrainz.org/doc/MusicBrainz_Database/Download , https://musicbrainz.org/doc/About/Data_License et https://musicbrainz.org/doc/MusicBrainz_API
- **Encyclopaedia Metallum** : référence possible en vérification éditoriale ; **aucune extraction massive ni intégration de données sans autorisation et licence appropriées**.

## Suite nécessaire avant production

1. Fusionner et qualifier la mémoire `artist_encyclopedia.py`.
2. Examiner les tests de ce module, puis le fusionner séparément.
3. Raccorder la génération uniquement aux chemins privés déjà protégés par le workflow ; conserver l'écriture atomique et les garde-fous du Publisher.
4. Mettre en place un collecteur WDQS borné, avec état de pagination, reprise, métriques, vérification des quotas et stratégies de repli sur exports.
5. Mettre en correspondance les identités **seulement** avec des preuves supplémentaires ; distinguer explicitement identité, genre individuel et annonce de date.
6. Mesurer : nouvelles pistes uniques, homonymes, taux d'identités vérifiées, téléchargements évités, artistes réutilisés et nouvelles dates effectivement publiées.
