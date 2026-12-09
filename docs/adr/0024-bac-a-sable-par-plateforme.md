# ADR 0024 : bac à sable par plateforme

- Statut : proposée
- Date : 2026-12-09

## Contexte

L'exécution de commandes et de code doit être isolée sur chaque plateforme : fichiers,
réseau, ressources et durée (EF-OUT-05). La spécification technique (§ 10.2) donne l'ordre
des mécanismes et exige des limites par exécution (ET-SBX-01), un réseau coupé par défaut et
ouvert par liste blanche de domaines par projet (ET-SBX-02), le montage des seuls dossiers
autorisés (ET-SBX-03) et des images multi-architecture épinglées (ET-SBX-04).

## Décision

1. **Contrat `BacASable` 0.2.0** : ajoute `mecanisme` et `isolation_forte`. `preparer`
   reçoit limites, dossier de travail, montages, liste blanche et environnement ; `executer`
   rend code, sorties bornées, durée et dépassements.
2. **Choix** (`choisir_mecanisme`) : Podman, Docker, puis bubblewrap (Linux, Raspberry Pi),
   `sandbox-exec` (macOS), bubblewrap dans WSL2 (Windows), et en dernier le mode restreint.
   `detecter_mecanismes` essaie vraiment chaque mécanisme (un moteur arrêté ou des espaces de
   noms interdits ne comptent pas). `outils.yaml` peut en imposer un ; le choix est émis en
   télémétrie et affiché par `estran outils bac`.
3. **Conteneurs** : `--network none`, `--read-only`, `/tmp` en mémoire bornée, toutes les
   capacités retirées, `no-new-privileges`, mémoire, CPU, processus et taille de fichier
   limités, mêmes UID que l'utilisateur ; le dossier de travail à `/travail`, les dossiers
   autorisés à `/dossiers/<nom>` (lecture seule sauf autorisation). Image
   `python:3.12-slim` épinglée par l'empreinte de son index multi-architecture, téléchargée
   une fois hors des limites de durée.
4. **bubblewrap** : tous les espaces de noms séparés (réseau compris), système en lecture
   seule, ni dossier personnel ni `/tmp` de l'hôte, environnement vidé ; limites par
   `setrlimit` (mémoire virtuelle, temps processeur, taille de fichier, processus au-delà de
   ceux déjà lancés). **WSL2** reprend les mêmes arguments dans la distribution par défaut,
   limites par `prlimit`. **sandbox-exec** : profil qui coupe le réseau, interdit l'écriture
   hors du travail et des montages en écriture, et cache le dossier personnel hors d'eux.
5. **Liste blanche de domaines** : un mandataire HTTP filtrant par exécution (CONNECT pour
   HTTPS, sans inspection du contenu), protégé par un jeton aléatoire, qui refuse tout domaine
   hors liste et toute adresse non publique. Le bac n'atteint que lui : réseau interne
   `estran-bac` pour Docker (mandataire sur sa passerelle) ; pour bubblewrap, socket Unix
   montée dans le bac et relais local, le bac restant sans réseau ; pour `sandbox-exec`, seul
   le port local du mandataire est permis.
6. **Mode restreint** : dossier jetable, environnement vidé, délai, sortie et (POSIX) limites
   du noyau ; il n'isole ni les fichiers ni le réseau. Les outils d'exécution déclarent alors
   `approbation_requise` et la politique soumet chaque exécution au propriétaire, quelle que
   soit la règle de la catégorie « exécution ».

## Conséquences

- Testés en vrai ici et en CI Linux : Docker et bubblewrap (isolation, montages, réseau
  coupé, liste blanche). `sandbox-exec`, WSL2 et Podman sont écrits mais restent à essayer sur
  leurs machines (`estran outils bac --essai`, workflow « Multiplateforme »).
- Podman sans privilèges : la liste blanche n'est pas encore prise en charge (la passerelle de
  son réseau n'est pas sur l'hôte) ; sans liste, il fonctionne. WSL2 : réseau coupé seulement.
- Le mode restreint ne limite ni la mémoire ni les processus sous Windows ; il reste soumis à
  approbation. L'assistant d'installation (lot 5) proposera d'installer un moteur de
  conteneurs.
- `RLIMIT_AS` borne la mémoire virtuelle, ce qui peut gêner des environnements qui en
  réservent beaucoup (JVM, Go) sous bubblewrap ; les conteneurs n'ont pas ce défaut.
