# ADR 0040 : files des ressources partagées, avec priorité et quota par agent

- Statut : proposée
- Date : 2026-12-09

## Contexte

Plusieurs agents tournent sur la même machine (3 à 5 sur un serveur, 1 ou 2 sur un
Raspberry Pi). Certaines ressources ne supportent qu'un ou deux usages à la fois sans
affamer le reste : l'embedding local sur CPU, le modèle local (Ollama, vLLM… sur la machine
GPU) et le CPU des exécutions en bac à sable. Les ressources partagées DOIVENT être réparties
par file avec priorité et quota par agent (EF-AGT-04). Jusqu'ici, seul l'embedding avait une
file : un verrou de fichier, sans priorité ni quota (ADR 0014).

## Décision

1. **Une table `jeton_ressource` dans `commun.db`** (migration commune `0008`). Chaque usage
   prend un jeton : `attente`, puis `accorde` dans la limite de la capacité de la ressource,
   puis `fini`. Les transactions sont courtes (`BEGIN IMMEDIATE`), comme pour le bus ; les
   processus qui attendent repassent toutes les 200 ms. Pas de service supplémentaire.
2. **Règle de choix** (`estran.core.ressources.choisir`, pure) : parmi les jetons en attente,
   d'abord les agents dans leur quota, puis la priorité de l'agent (1 la plus haute), puis
   l'ancienneté. Un agent au-delà de son quota n'est servi que si personne d'autre n'attend :
   la ressource ne reste jamais inutilisée, et il n'y a pas de famine entre égaux.
3. **Quota** : secondes d'usage par heure glissante, par agent et par ressource
   (`quotas` dans le profil). Les jetons finis restent une heure pour ce calcul.
4. **Robustesse** : le processus qui attend ou tient un jeton le renouvelle (`vu_le`) ; au-delà
   du bail de la ressource (60 s par défaut), un jeton muet est écarté et la file avance.
   Un bloc annulé rend son jeton tout de suite.
5. **Configuration** (`agents.yaml`, relu à chaud) : section `ressources` (capacité et bail ;
   par défaut `embedding` 1, `modele_local` 1, `cpu` 2) et, par profil, `priorite` et
   `quotas`. Un quota sur une ressource inconnue est refusé. Une ressource absente de la
   configuration n'a pas de file.
6. **Ce qui passe par les files** :
   - `embedding` : chaque lot d'indexation du RAG et des résumés du forum (la file remplace
     le verrou de fichier quand l'agent tourne sous le superviseur ; la commande
     `estran rag indexer` garde le verrou). Les requêtes de recherche restent prioritaires
     dans le processus et ne font pas la queue ;
   - `modele_local` : chaque appel à un modèle `compatible-openai`, hors du délai de l'appel
     et hors du span `modeles.generer` (l'attente ne fausse ni le délai ni la latence) ;
   - `cpu` : chaque exécution de commande ou de code en bac à sable.
   Les sous-agents (ADR 0029) passent par les mêmes files, sous le nom de leur parent.
7. **Visibilité** : `estran agents ressources` affiche, par ressource, les jetons en cours, en
   attente et l'usage de chaque agent sur l'heure ; les événements `ressources.accord`
   (avec le temps d'attente) et `ressources.perime` vont dans la télémétrie.

## Conséquences

- Un agent bavard ne peut plus monopoliser le modèle local ou le CPU du Raspberry Pi.
- L'attente d'une ressource ralentit l'agent sans le faire échouer ; le temps d'attente est
  mesuré et pourra nourrir une alerte (lot 5).
- Une interrogation toutes les 200 ms par processus en attente coûte peu en SQLite WAL pour
  quelques agents ; au-delà, un mécanisme de réveil pourra remplacer l'interrogation.
- Une ressource par machine GPU (plusieurs serveurs de modèles locaux) n'est pas distinguée :
  tous les modèles `compatible-openai` partagent la file `modele_local`.
