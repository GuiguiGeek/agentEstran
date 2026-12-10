# ADR 0052 : passerelle des modèles partagée et processus d'agents allégés

- Statut : proposée
- Date : 2026-12-10

## Contexte

La cible du Raspberry Pi est de rester sous 1 024 Mo de RAM pour le superviseur et deux
agents, hors modèles (ET-PLT-03, EF-QUA-02). L'outil d'endurance (ADR 0051) mesurait
938 Mo au plus fort d'un passage de charge (20 cartes, 2 agents, modèles simulés) :

| Processus | RSS |
|---|---|
| superviseur | 165 Mo |
| agent 1 | 375 Mo |
| agent 2 | 382 Mo |

L'import de LiteLLM coûte à lui seul environ 260 Mo par processus (plus de 2 000 modules de
types pydantic, dont ceux du SDK OpenAI). Il était déjà différé au premier appel, mais tout
agent fait un appel : chaque agent finissait par le charger. Il n'existe pas de réglage de
LiteLLM qui allège cet import, et LiteLLM reste épinglé en 1.111.1 pour des raisons de
sécurité. Le reste d'un agent (~115 Mo) venait pour un quart de la CLI complète (sauvegardes,
dulwich, Alembic) et de l'API web (FastAPI, uvicorn), importées sans servir.

Contraintes : aucune dépendance nouvelle, Windows, macOS, Linux et Pi traités de la même
façon, isolation des agents conservée (un crash ou un agent fautif ne touche pas les
autres), aucun changement des contrats.

## Décision

1. **Passerelle des modèles** (`modules/modeles/passerelle.py`). Le superviseur lance un
   processus `python -m estran.modules.modeles.passerelle`, seul à importer LiteLLM. Les
   agents et sous-agents reçoivent un `FournisseurPasserelle` (même contrat
   `FournisseurModele` 0.1.0) au lieu de `FournisseurLiteLLM`.
   - **Transport** : TCP sur `127.0.0.1`, port choisi par le système, une connexion par
     appel, une ligne JSON par message (bibliothèque standard seule). Le flux
     (`generer_en_flux`) envoie un message par morceau.
   - **Authentification** : jeton aléatoire tiré par le superviseur à chaque démarrage,
     transmis aux enfants par la variable `PASSERELLE_ESTRAN_JETON` ; l'adresse est publiée
     dans `<racine>/passerelle.json`, dont le chemin est dans `PASSERELLE_ESTRAN`. Pas de
     préfixe `ESTRAN_`, réservé aux surcharges d'`estran.yaml`. Le bac à sable ne transmet
     pas ces variables (liste fermée).
   - **Isolation** : la passerelle est sans état. L'agent envoie l'entrée du registre qu'il
     utilise (sa configuration relue à chaud) ; budgets, réessais, replis, files de
     ressources partagées, traces et coût restent dans l'agent. Les erreurs LiteLLM sont
     traduites dans la passerelle et retraversent avec leur type (`ErreurQuota`,
     `ErreurConfiguration`…) et leur message d'aide. Les clés d'API sont lues dans le coffre
     par la passerelle : l'agent n'en a plus besoin pour les modèles.
   - **Pannes** : un appel qui ne joint pas la passerelle relit l'adresse et attend jusqu'à
     60 s (démarrage, relance), puis échoue en `ErreurTemporaire` : `AppelModeles` réessaie
     puis passe au repli. Le superviseur relance la passerelle avec le même délai croissant
     que les agents. La passerelle s'arrête quand son entrée standard se ferme, donc aussi
     si le superviseur est tué. Un appel sans réponse au-delà du délai du modèle plus 30 s
     échoue en erreur temporaire.
   - **Réglage** : `superviseur.passerelle_modeles` (vrai par défaut). Faux, ou agent lancé
     hors superviseur : LiteLLM est chargé dans l'agent, comme avant.
2. **Agents allégés** :
   - `python -m estran agent|sous-agent` passe par `estran/cli_processus.py`, sans importer
     la CLI complète (même chose dans le cœur gelé du bureau) ;
   - le paquet `modules/superviseur` charge ses noms à la demande (PEP 562) : un agent
     n'importe plus le service du superviseur ni l'API web ;
   - Alembic n'est importé que pour lire ou migrer un schéma.

## Mesures

Même passage (`evals/endurance/endurance.py charge --cartes 20 --agents 2`), même machine
x86-64 : à refaire sur le Pi, où les valeurs absolues seront un peu plus basses (code
ARM64), mais la part de LiteLLM est la même.

| Processus | Avant | Après |
|---|---|---|
| superviseur | 165 Mo | 143 Mo |
| passerelle | — | 274 Mo |
| chaque agent | ~378 Mo | ~105 Mo |
| autres (bac à sable) | — | 17 Mo |
| **total (maximum)** | **938 Mo** | **643 Mo** |

Débit inchangé ou meilleur (25,5 puis 30,2 cartes par minute). Un passage d'endurance de
5 minutes avec un agent tué toutes les 90 s : 3 crashs, chaque agent relancé, aucune action
en double, 30 cartes terminées, mémoire de la passerelle stable (274,4 puis 274,9 Mo).

Chaque agent de plus coûte désormais l'agent seul : le gain grandit avec le nombre d'agents
(3 à 5 agents sur un serveur).

## Conséquences

- Un processus de plus sur la machine, supervisé. La charge du superviseur ne change pas.
- La passerelle sérialise les messages en JSON : négligeable devant la latence d'un modèle.
- Un agent pourrait demander à la passerelle n'importe quelle entrée de registre : il le
  pouvait déjà en direct (même utilisateur système, même coffre). Aucun recul d'isolation.
- `EmbedderReseau` (RAG par serveur d'embedding) importe encore LiteLLM dans le processus
  qui l'utilise ; il n'est pas employé par les agents aujourd'hui.
- Piste suivante si la marge manque : l'embedding ONNX local (`EmbedderONNX`) est chargé
  par chaque agent quand le modèle E5 est installé ; il pourrait passer par la même
  passerelle.
