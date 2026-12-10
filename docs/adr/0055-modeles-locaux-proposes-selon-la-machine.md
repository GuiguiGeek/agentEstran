# ADR 0055 : modèles locaux proposés selon la machine

- Statut : proposée
- Date : 2026-12-10

## Contexte

L'assistant de premier lancement (ADR 0043) détecte la machine mais concluait seulement
« modèle de langage local : trop lent ici » sans carte graphique de 8 Go. Guillaume demande
qu'Estran propose des modèles locaux adaptés à la configuration détectée, même un tout petit
modèle qui tourne sur le processeur : sa machine de test Windows a 16 Go sans carte dédiée,
et le Raspberry Pi 5 est une cible.

Contraintes : tout gratuit, aucune dépendance nouvelle (LiteLLM reste épinglé en 1.111.1),
pas de moteur d'inférence embarqué dans Estran, Windows, macOS, Linux et Pi traités pareil.

## Décision

1. **Serveur de modèles : Ollama, installé à part.** Gratuit sur les quatre plateformes, il
   expose une API compatible OpenAI (`/v1`) déjà appelée par LiteLLM via le fournisseur
   `compatible-openai`. Estran n'installe rien ; il explique comment installer Ollama selon
   le système (lien officiel, étapes), puis le détecte. LM Studio (1234) et llama.cpp
   (`llama-server`, 8080) sont aussi détectés.
2. **Catalogue en données** (`modules/assistant/catalogue_locaux.yaml`, remplaçable par
   `config/modeles_locaux.yaml`) : étiquette Ollama, paramètres totaux et actifs (modèles à
   experts), taille téléchargée, mémoire en marche, fenêtre inscrite au registre, rang de
   qualité, niveaux visés, licence. Relevé le 10 décembre 2026 sur ollama.com : Qwen 3.5
   (0,8 B à 35B-A3B), Gemma 4 (E4B, 26B-A4B), gpt-oss 20B. Toutes licences ouvertes.
3. **Règle de choix** (`modules/assistant/modeles_locaux.py`, pure et testée) :
   - matériel : carte graphique dédiée si le modèle tient dans 95 % de sa mémoire, mémoire
     unifiée Apple (70 % de la RAM), sinon processeur ;
   - mémoire laissée au modèle sur processeur : RAM moins la réserve du système (30 %, au
     moins 3 Go, sur un poste à écran ; 20 % sur un serveur ou un Pi) moins 1 Go pour Estran ;
   - vitesse estimée = débit mémoire utile / poids actifs (génération bornée par la
     mémoire). Débits prudents : x86 28 Go/s, ARM 12, Pi 6, Apple 60, carte graphique 250 ;
   - classes : rapide ≥ 15 tokens/s, correcte ≥ 6, lente ≥ 2,5, sinon trop lente ;
   - conseillé : le meilleur rang qui tient et reste au moins « correcte ». Le plus petit
     est toujours proposé ; si rien ne tient, c'est lui le conseillé, avec un avertissement.
   Exemples : PC Windows 16 Go → Gemma 4 E4B ou Qwen 3.5 4 B ; Pi 5 8 Go → Qwen 3.5 0,8 B ;
   carte de 24 Go → 27 B sur la carte ; serveur 64 Go → Qwen 3.5 35B-A3B sur processeur.
4. **Ajout au registre** : l'entrée `local-<étiquette>` (prix nul, `tokenizer: estimation`,
   `delai_s: 600`, `sortie_max` 4 096) est ajoutée à `modeles.yaml` sans toucher aux
   commentaires (`yaml_edition.ajouter_element`), puis vérifiée comme un serveur local :
   joignable et modèle présent, il devient utilisable et entre dans les affectations.
5. **Téléchargement** : si Ollama répond, Estran lui demande `POST /api/pull` en tâche de
   fond et l'interface relit l'avancement toutes les 2 s, seulement pendant un
   téléchargement. À la fin, le modèle est inscrit et vérifié.
6. **Interface** : composant `ModelesLocauxProposes`, dans l'étape « Modèles de langage » de
   l'assistant et en tête de Configuration > Registre de modèles (le formulaire du registre
   est rechargé après un ajout pour ne pas écraser l'entrée). Modèles trop lourds repliés
   dans un `details`.

API : `GET /api/assistant/modeles/locaux`, `POST /api/assistant/modeles/locaux`
(`{identifiant, point_acces}`), `POST /api/assistant/modeles/locaux/telecharger`.

## Conséquences

- Une installation sans aucune clé d'API peut faire tourner un agent, lentement sur un
  petit processeur. Le niveau expert reste mieux servi par un fournisseur en ligne.
- Les estimations sont des ordres de grandeur, à confronter aux mesures de la recette
  matériel (Pi 5, poste Windows) ; les seuils et débits sont des constantes du module.
- La fenêtre inscrite (8 k à 32 k) est volontairement modeste : Ollama doit servir au moins
  cette taille de contexte (`OLLAMA_CONTEXT_LENGTH`), sinon il tronque.
- Le catalogue vieillit : le mettre à jour est une modification de données, sans code.
