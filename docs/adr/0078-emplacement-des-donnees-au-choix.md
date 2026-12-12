# ADR 0078 : emplacement des données au choix, et leur déplacement

- Statut : proposée
- Date : 2026-12-12

## Contexte

Toutes les données d'Estran (configuration, bases, mémoire, bible, dépôt d'état, objets,
journaux) vivent dans un seul dossier, `%LOCALAPPDATA%\Estran` sous Windows (spécifications
techniques 11.1). Guillaume a peu de place sur C: et ne voyait ce chemin nulle part dans
l'interface. Il faut l'afficher, pouvoir ouvrir ce dossier, et pouvoir le mettre ailleurs
(D:…), à l'installation comme plus tard, en déplaçant proprement ce qui existe.

Contraintes :

- la configuration est elle-même dans ce dossier (`config/`), l'application de bureau lance le
  cœur avec lui comme dossier courant : le choix ne peut pas vivre dans `estran.yaml` (la clé
  `dossier_donnees` existante ne déplace que les bases, pas la configuration) ;
- toute variable d'environnement `ESTRAN_*` est lue comme une surcharge de `estran.yaml` ;
- sous Windows, un fichier ouvert ne se supprime pas, et une base SQLite ouverte ne se copie
  pas proprement ;
- un service (tâche planifiée, unité systemd, LaunchAgent) peut avoir été installé avec
  l'ancien dossier comme dossier de travail.

## Décision

1. **Pointeur** : le fichier texte `emplacement.txt` du dossier par défaut, une ligne, le
   chemin absolu du vrai dossier (UTF-8, ou UTF-16 avec BOM quand l'installateur NSIS l'écrit).
   `PlateformeLocale.dossier_donnees()` le suit ; `dossier_donnees_defaut()` donne l'ancien
   défaut. Un pointeur vers un dossier disparu (disque débranché) est suivi quand même :
   `bureau preparer` échoue avec un message clair plutôt que de repartir à vide ;
   `estran donnees emplacement --oublier` revient au défaut sans rien supprimer.
2. **Déplacement, Estran arrêté** (`modules/plateforme/emplacement.py`) : verrou du
   superviseur pris ; copie de chaque fichier (sauf `bureau.jeton`, `interface.json`,
   `superviseur.lock`, propres au processus) avec un marqueur de copie en cours ; contrôle des
   tailles et `PRAGMA quick_check` de chaque base copiée ; puis seulement, écriture du
   pointeur ; enfin, l'ancien dossier est vidé (attribut lecture seule des objets Git levé)
   et ne garde que `emplacement.txt` et une note lisible `OU-SONT-LES-DONNEES.txt`. Un échec
   avant le pointeur retire la copie partielle : rien ne change. Ce qui résiste à la
   suppression est listé, les données étant déjà en sécurité. La cible doit être vide ou
   absente (un ancien emplacement, qui ne contient que le pointeur, est accepté), hors de la
   source, accessible en écriture, avec la taille des données plus 200 Mo de libre.
3. **Demande, puis relance** : l'interface note `deplacement-demande.json` dans le dossier par
   défaut, puis arrête le superviseur. Le processus qui sort renvoie le code **75** si une
   demande attend. Le déplacement se fait au lancement suivant, avant l'ouverture de toute
   base : dans `estran bureau preparer` (application de bureau) et au lancement de
   `superviseur`, `interface` ou `assistant` (services, ligne de commande). La demande est
   retirée avant de commencer (un échec ne se répète pas) ; le résultat est noté dans
   `deplacement-dernier.json` et affiché. L'application de bureau pose `BUREAU_ESTRAN=1` sur le
   cœur qu'elle lance ; sur le code 75, elle n'y voit pas un plantage : elle affiche
   « Déplacement des données… », met son propre journal en attente, relance `bureau preparer`,
   reprend les nouveaux chemins et relance le cœur aussitôt. Les services relancent sur
   échec, donc aussi sur 75.
4. **Ancien dossier courant** : au lancement, si le dossier courant contient un pointeur et
   pas de `config/`, Estran s'y déplace (`suivre_pointeur`) : un service installé avant le
   déplacement continue de fonctionner.
5. **Interface** : page « Emplacement des données » (groupe « Données » des paramètres) avec le
   chemin, la taille, la place libre, « Ouvrir le dossier » (explorateur de la machine
   d'Estran), le dernier déplacement, la demande en attente (annulable) et le choix d'un
   nouvel emplacement : autres disques assez grands proposés, ou chemin saisi, vérifié avant
   de confirmer. Routes `/api/emplacement` (lecture, `verifier`, `deplacer`, `demande`,
   `ouvrir`), session exigée. Si `dossier_donnees` de `estran.yaml` ou `--racine` fixe la
   racine, la page l'explique et ne propose pas de déplacement.
6. **Premier lancement** : étape « Emplacement des données » de l'assistant, juste après le
   compte, avant que des données s'accumulent. **Installation Windows** : une question (non
   posée en mise à jour, en silencieux ou si des données existent) puis un sélecteur de dossier
   écrivent le pointeur ; « D:\ » donne « D:\Estran ».
7. Ligne de commande : `estran donnees emplacement [--deplacer DOSSIER | --annuler |
   --oublier] [--json]` ; déplace tout de suite si Estran est arrêté, sinon note la demande.

## Conséquences

- Plus rien d'Estran ne grossit sur le disque système une fois le dossier déplacé (hors le
  pointeur et le cœur installé dans `%LOCALAPPDATA%\Programs`).
- Un déplacement arrête les agents le temps de la copie (de quelques secondes à quelques
  minutes selon la taille) ; les sessions de l'interface sont à rouvrir.
- Le déplacement double temporairement l'espace occupé sur le disque cible seulement.
- Pas d'optimisation par renommage sur un même disque : toujours copie vérifiée, plus sûre.
- Non essayé sur un vrai Windows (copie, `os.startfile`, installateur) : à vérifier avec le
  prochain installateur.
