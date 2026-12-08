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
