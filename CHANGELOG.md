# Journal des modifications

Format inspiré de [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) ; versionnement
sémantique du produit, des contrats de modules et du format du dépôt d'état (ET-QUA-03).

## [Non publié]

### Ajouté

- Démarrage automatique avec la machine (EF-PLT-03, étape 1.9) : service systemd utilisateur
  avec persistance de session sous Linux et Raspberry Pi, service systemd système en option
  (Pi, VPS), LaunchAgent sous macOS, tâche planifiée à l'ouverture de session sous Windows avec
  repli sur la clé Run. Commande `estran demarrage installer|desinstaller|etat`, avec
  `--simuler` pour voir les fichiers et commandes sans rien modifier.
- Contrat `Plateforme` 0.2.0 : ajout de `desinstaller_demarrage_auto` et
  `demarrage_auto_installe`.
- Squelette du projet : paquet Python `estran` (uv, Python 3.12), 23 contrats de modules
  versionnés, configuration `estran.yaml` validée avec surcharge `ESTRAN_*`, chargeur de
  plugins par points d'entrée, plateforme par défaut, ligne de commande `estran`.
- Test d'architecture du sens des dépendances (ET-ARC-01) et tests de conformité des contrats.
- Intégration continue gratuite sur Linux x64, et matrice multiplateforme (Linux arm64,
  Windows, macOS ARM et Intel) lancée à la main.
- README, plan de développement par lots et première décision d'architecture.
