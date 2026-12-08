# ADR 0003 : registre de modèles, réessais et LiteLLM

- Statut : proposée
- Date : 2026-12-08

## Contexte

Les modèles doivent être interchangeables par configuration, sans code (EF-MOD-03, EF-MOD-04) :
Claude, Gemini et un modèle local servi par Ollama ou vLLM sur une machine GPU du réseau. Les
spécifications techniques (section 3) retiennent LiteLLM comme implémentation par défaut de
`FournisseurModele`. LiteLLM a été compromis deux fois sur PyPI en 2026 (versions 1.82.7 et
1.82.8 en mars, 1.107.0 en octobre), avec vol d'identifiants à l'installation.

## Décision

1. **Deux fichiers relus à chaud.** `modeles.yaml` (registre) et `roles.yaml` (niveaux, rôles,
   surcharges par agent) sont validés ensemble par Pydantic et produisent un objet immuable
   `ConfigModeles`, substitué à l'ancien seulement s'il est entièrement valide (ET-CFG-02).
   Les erreurs citent le fichier, la ligne, l'emplacement et la correction, en français.
   Schémas JSON publiés dans `config/schemas/`.
2. **Chaîne de modèles.** Pour un niveau : la liste ordonnée de `roles.yaml`, chaque modèle
   suivi de ses replis déclarés (`repli`), sans doublon. Pour un rôle : le modèle affecté puis
   ses replis. Les cycles de replis sont refusés au chargement.
3. **Réessais dans le noyau, pas dans LiteLLM.** `AppelModeles` (noyau) applique ET-BCL-02 :
   erreur temporaire ou délai dépassé, réessai avec délai exponentiel et aléa (3 essais par
   défaut, réglable par modèle), puis repli ; quota ou configuration, repli immédiat ; erreur
   permanente, remontée sans repli (l'escalade appartient au routeur). LiteLLM est appelé avec
   `num_retries=0`. Le noyau reçoit une fabrique de fournisseurs et ne connaît pas LiteLLM.
4. **Coût calculé avec les prix du registre** (EF-BUD-02), cache lu et écrit compris ; un prix
   de cache absent compte au prix d'entrée, par prudence.
5. **Secrets par nom.** Le registre ne contient que le nom du secret. En attendant le Coffre,
   un lecteur de développement lit la variable d'environnement de même nom en majuscules.
6. **Chaîne d'approvisionnement.** LiteLLM est épinglé à une version exacte, verrouillée avec
   empreintes dans `uv.lock`, et uv ignore toute version publiée depuis moins de 7 jours
   (`exclude-newer = "7 days"`). LiteLLM est importé au premier appel seulement, avec sa table
   de prix embarquée (aucun téléchargement) et sans télémétrie.

## Conséquences

- Remplacer LiteLLM par des SDK natifs reste possible : il suffit d'un autre
  `FournisseurModele` déclaré par point d'entrée.
- Monter LiteLLM de version est un acte délibéré : vérifier les avis de sécurité, puis
  changer l'épinglage dans `pyproject.toml`.
- L'import de LiteLLM coûte quelques secondes ; il n'a lieu qu'au premier appel de modèle.
- Le comptage « api » passe par le tokenizer de LiteLLM (local) ; l'API de comptage de chaque
  fournisseur pourra être branchée au lot 2 (compaction).
