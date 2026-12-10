# Déclaration d'accessibilité

Le projet Estran s'engage à rendre son interface accessible, conformément à l'article 47 de
la loi n° 2005-102 du 11 février 2005.

Cette déclaration s'applique à l'**interface web locale d'Estran** : pages de l'application,
portail de connexion et assistant de premier lancement, servis par `estran interface` et par
l'application de bureau. Elle est aussi affichée dans l'interface (« Accessibilité », en pied
de chaque page).

## État de conformité

État : **audit interne en cours : partiellement vérifié**.

L'audit interne du 10 décembre 2026, sur le référentiel RGAA 4.1.2, n'est pas terminé :
11 critères demandent encore un contrôle manuel avec des technologies d'assistance. Tant que
ce contrôle manque, aucune mention « partiellement conforme » ou « totalement conforme »
n'est revendiquée.

## Résultats des tests

Grille complète : [grille-rgaa-4.1.2.yaml](grille-rgaa-4.1.2.yaml).

- 62 critères conformes ;
- 0 critère non conforme ;
- 33 critères non applicables ;
- 11 critères à vérifier manuellement.

Taux provisoire : 100 % des critères applicables déjà vérifiés sont respectés (62 sur 62).

### Critères à vérifier manuellement

Ils demandent un lecteur d'écran ou un jugement page par page, que les tests automatiques ne
remplacent pas : 7.1 (compatibilité des composants avec les technologies d'assistance), 8.2
(validité du code généré), 8.7 (changements de langue dans les contenus produits par
l'agent), 9.3 (pertinence des listes), 10.2 et 10.3 (sans feuilles de styles), 10.8
(contenus cachés), 10.9 et 10.10 (information par la forme, la taille ou la position), 12.8
(ordre de tabulation), 13.5 (contenus cryptiques).

### Défauts trouvés et corrigés pendant l'audit

- 5.4 : le tableau des opérations de la chronologie n'avait pas de titre ; il en a un.
- 10.13 : l'infobulle des graphiques ne se masquait pas par Échap et disparaissait au
  passage du pointeur ; elle se masque désormais par Échap et reste survolable.
- 11.5 et 11.6 : les sections du formulaire de configuration n'étaient pas des groupes
  nommés ; elles le sont par leur résumé.
- 11.13 : l'identifiant et l'adresse de la boîte e-mail n'indiquaient pas leur finalité
  (`autocomplete`).
- 12.1, 12.3 et 12.4 : un seul système de navigation ; un plan du site est ajouté, lié
  depuis le pied de chaque page.

## Établissement de cette déclaration

Déclaration établie le 10 décembre 2026, à partir d'un audit interne.

Technologies utilisées : HTML, CSS, JavaScript (React, react-aria-components), WAI-ARIA.

Tests automatiques, à chaque modification de l'interface (intégration continue) :

- axe-core (règles WCAG 2.2 A et AA) sur chaque page et chaque thème livré, polices et
  contraste élevé compris (`ui/e2e/accessibilite.spec.ts`) ;
- parcours au clavier, affichage à 320 px, animations réduites, erreurs de formulaire
  (`ui/e2e/recette.spec.ts`, `ui/e2e/parcours.spec.ts`) ;
- espacement du texte redéfini, plan du site, infobulles, finalité des champs
  (`ui/e2e/rgaa.spec.ts`) ;
- contrastes des thèmes, tableaux de données, éléments obligatoires, absence de cadre, de
  média et de raccourci d'une touche (`tests/themes/`, `tests/conformite/test_rgaa.py`).

Environnement des tests automatiques : Chromium (Playwright) sous Linux. Contrôles manuels
prévus : NVDA et JAWS avec Firefox et Chrome sous Windows, VoiceOver avec Safari sous macOS,
Orca avec Firefox sous Linux, et les trois moteurs de l'application de bureau (WebView2,
WebKitGTK, WKWebView).

## Retour d'information et contact

Si vous n'arrivez pas à accéder à un contenu ou à un service, signalez-le en ouvrant un
ticket sur le dépôt du projet : une alternative accessible vous sera proposée.

## Voies de recours

Si vous avez signalé un défaut d'accessibilité sans obtenir de réponse satisfaisante, vous
pouvez écrire au Défenseur des droits ou contacter son délégué dans votre région.

## Mise à jour

Un audit RGAA complet est refait avant chaque version majeure (ET-ACC-04), et cette
déclaration mise à jour avec lui ; le RGAA 5 remplacera la version 4.1.2 dès sa publication.
