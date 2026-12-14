# Ondes — politique commune d'exploration (lot 1)

## Contrat
- Les règles d'accès technique sont distinctes de la qualification de l'événement et de la publication.
- Le domaine concurrent `sueurdemetal.com` et ses sous-domaines sont exclus indépendamment de robots.txt.
- Le module hors réseau `automation/common/ondes_robots_policy.py` produit des décisions liées à l'origine exacte, réévaluées par chemin et agent.
- HTTP 404, HTTP 200 vide/commentaires seuls, déclaration sitemap seule ou aucune règle applicable : exploration possible sous réserve des autres protections.
- 401/403/429, redirections, 5xx, erreurs de transport, documents non reconnus et exclusions applicables : retenus.
- Les directives de cadence applicables nécessitent un mécanisme de planification adapté. Ne pas transformer cette retenue temporaire en exclusion définitive du domaine.
- Les transports, identités d'agent historiques, budgets et règles éditoriales existants restent inchangés.

## Exigence de non-régression fonctionnelle
Ce chantier doit augmenter la couverture, pas ajouter une étape de validation. Toute annonce qui satisfait les critères actuels du Publisher doit rester publiable automatiquement. Aucun nouveau quorum de sources, aucune validation humaine supplémentaire, aucune obligation de recouper une donnée officielle déjà suffisante. Les recherches indépendantes sont destinées aux champs encore non prouvés, pas à requalifier systématiquement les fiches déjà valides. Une commune administrative suffisamment prouvée doit rester cartographiable sans exiger une adresse précise du site. Mesurer les gains ET les pertes, les refus et les nouvelles publications ; corriger toute régression avant déploiement.

## Déploiement progressif
1. Socle commun et adaptation du lecteur de rapprochement artiste/festival (cette PR).
2. Concerts : inventorier les appelants de discover.robots_allow, source_evidence_probe.safe_fetch et les adaptateurs spécialisés ; conserver DNS/TLS et caches.
3. Festivals : examiner le transport générique et les collecteurs spécialisés ; éviter les vérifications redondantes.
4. Radios, Sorties et Lieux permanents : identifier les transports réels, interfaces API et sources avec règles contractuelles distinctes ; ne pas appliquer aveuglément une politique de crawling aux exports autorisés.
5. Mesurer les refus, absences, sources accessibles, délais et gains de couverture. Prévoir un cache borné par origine et date d'expiration. Respecter les délais de collecte sans perdre les candidats ; prévoir une reprise planifiée.

Ce premier lot n'installe pas encore de cache réseau partagé ni de filtre global à tous les transports. Aucun changement de catalogue ni du Publisher.
