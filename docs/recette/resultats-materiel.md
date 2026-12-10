# Fiche de résultats de la recette matériel

À remplir en suivant le [guide de recette matériel](guide-materiel.md). Statuts : ✓ réussi,
✗ échoué, — pas fait. Rapports JSON : `docs/recette/rapports/`.

## 0. Machines

| Machine | Système | Détails |
| --- | --- | --- |
| PC | | |
| Mac | | |
| Raspberry Pi 5 | Raspberry Pi OS 64 bits | RAM : … Go ; SD ou SSD : … |

## 1. Clé de signature

| Point | Statut | Note |
| --- | --- | --- |
| Clé créée et sauvegardée hors machine | — | |
| Secrets et variable GitHub posés | — | |
| Installateurs linux-x64 avec `.sig` | — | lien du passage : |

## 2. Vraies clés d'API

| Modèle | Statut | Latence | Note |
| --- | --- | --- | --- |
| gemini-leger | — | | |
| claude-standard | — | | |
| claude-expert | — | | |
| local-leger | — | | |

## 3. Jeu de tâches réel

Rapport : `rapports/taches-reel.json`

| Mesure | Valeur |
| --- | --- |
| Tâches réussies (sur 9) | |
| Qualité moyenne | |
| Coût total | |
| Latence médiane | |
| Niveaux utilisés | |

## 4. Raspberry Pi 5 : mesures et charge

| Mesure | Valeur | Cible Pi | Statut |
| --- | --- | --- | --- |
| Démarrage jusqu'au tableau de bord | | < 15 s | — |
| RAM du cœur, 2 agents (repos) | | < 1 024 Mo | — |
| Surcoût du harnais par tour | | < 300 ms | — |
| Recherche RAG, 100 000 portions | | | — |
| Embedding | | | — |
| Rappel@10 du RAG | | | — |
| Température au repos / en charge | | | — |

Charge (`rapports/charge-pi.json`) :

| Mesure | Valeur |
| --- | --- |
| Cartes terminées / créées | |
| Débit (cartes par minute) | |
| Latence p50 / p95 | |
| RAM max / médiane | |
| Processeur moyen | |

| Verdict | Statut |
| --- | --- |
| Aucune action en double | — |
| Aucune carte bloquée | — |
| Points de sauvegarde créés | — |
| RAM sous 1 024 Mo pour 2 agents | — |

## 5. Endurance de 72 h

Rapport : `rapports/endurance-72h.json` ; répétition : `rapports/endurance-1h.json`.

| Mesure | Valeur |
| --- | --- |
| Dates de début et de fin | |
| Cartes créées / terminées | |
| RAM max / médiane / pente (Mo/h) | |
| Crashs provoqués / repris | |
| Erreurs du superviseur | |
| Coût réel | |
| Température max, `get_throttled` final | |

| Verdict | Statut |
| --- | --- |
| Aucune action en double | — |
| Chaque agent tué relancé | — |
| Aucune carte bloquée | — |
| Points de sauvegarde créés | — |
| RAM sous 1 024 Mo pour 2 agents | — |
| Pas de fuite mémoire (< 5 Mo/h) | — |

## 6. Telegram

| Étape | Statut | Note |
| --- | --- | --- |
| Message d'essai reçu | — | |
| Commandes (`/aide`, `/statut`, `/tache`…) | — | |
| Autre compte ignoré | — | |
| Approbation par Telegram | — | |

## 7. IMAP

| Étape | Statut | Note |
| --- | --- | --- |
| Indexation (fournisseur, durée) | — | |
| Recherche pertinente | — | |
| Boîte intacte (rien de lu ni déplacé) | — | |
| Retrait de la source | — | |

## 8. WebAuthn

| Authentificateur | Navigateur et système | Inscription | Connexion | Retrait |
| --- | --- | --- | --- | --- |
| | | — | — | — |
| | | — | — | — |

## 9. Lecteurs d'écran et Luciole

| Critère | Statut (C, NC, NA) | Lecteur et navigateur | Défaut trouvé |
| --- | --- | --- | --- |
| 7.1 | | | |
| 8.2 | | | |
| 8.7 | | | |
| 9.3 | | | |
| 10.2 | | | |
| 10.3 | | | |
| 10.8 | | | |
| 10.9 | | | |
| 10.10 | | | |
| 12.8 | | | |
| 13.5 | | | |

| Luciole | Statut |
| --- | --- |
| Fichiers ajoutés, `pytest tests/api -k polices` vert | — |
| Police « lisibilité » rendue en Luciole | — |
