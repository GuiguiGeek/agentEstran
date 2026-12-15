# ADR 0084 : liens vers les fichiers produits

- Statut : proposée
- Date : 2026-12-15
- Demande : Guillaume, 15 décembre (six corrections de l'interface, point 5)

## Contexte

Quand une tâche écrit un fichier, la conversation n'en montrait que le chemin, en texte, sans
lien. Seul l'onglet « Fichiers » du détail d'une carte (ADR 0060) affichait le contenu d'un
fichier texte, tronqué à 512 Ko ; rien pour une image, un PDF ou un tableur, ni pour ouvrir le
fichier avec son application. Exigence du 11 décembre : tout doit être visible et utilisable
depuis l'interface.

## Décision

1. **Une ligne par fichier produit**, dans la conversation et dans le détail (composant
   `ListeFichiers`, `ui/src/composants/Fichiers.tsx`) : le nom, son dossier et la date, puis :
   - le nom déplie un **aperçu** dans la page : texte, CSV en tableau (50 lignes), image ;
   - **« Ouvrir avec l'application »** : `POST /api/agents/{agent}/cartes/{id}/fichier/ouvrir`
     (`mode: "application"`) lance l'application associée au type sur la machine d'Estran
     (`os.startfile`, `open`, `xdg-open`) ;
   - **« Afficher dans le dossier »** (`mode: "dossier"`) : explorateur ouvert sur le fichier
     sélectionné sous Windows (`explorer /select,`) et macOS (`open -R`), sur son dossier
     ailleurs ;
   - **« Télécharger »** : `GET …/fichier/brut`, le fichier lui-même.
2. **Mêmes garde-fous que l'aperçu (ADR 0060)** : un seul résolveur
   (`vues.resoudre_fichier_carte`) pour l'aperçu, le téléchargement et l'ouverture. Seul un
   chemin qu'une action faite de la carte a écrit est admis, résolu dans le dossier de travail
   du projet ou un dossier autorisé d'`outils.yaml`. L'ouverture est une écriture (en-tête
   `X-Estran` exigé).
3. **Le navigateur n'interprète jamais un fichier produit** : `…/fichier/brut` ne sert en ligne
   que les images matricielles (PNG, JPEG, GIF, WebP) ; tout autre type, SVG et HTML compris,
   part en pièce jointe `application/octet-stream`, avec `X-Content-Type-Options: nosniff` et
   `Content-Security-Policy: sandbox`.
4. **Programmes : ouverture permise, après confirmation.** Guillaume a choisi de garder
   « Ouvrir » pour les exécutables (`.exe`, `.bat`, `.ps1`, `.sh`, `.py`, `.jar`…). Comme
   l'agent a pu écrire n'importe quoi, l'interface demande confirmation (fenêtre d'alerte,
   focus sur « Ne pas lancer ») avant de lancer un programme. « Afficher dans le dossier » et
   « Télécharger » restent sans confirmation.

## Conséquences

- L'ouverture a lieu sur la machine qui fait tourner Estran. Joint à distance (tunnel SSH,
  mandataire TLS), le bouton ouvre le fichier sur le serveur, pas chez soi : utiliser alors
  « Télécharger ».
- Une seule balise `img` dans l'interface : l'aperçu d'une image produite, nommée par son
  fichier (grille RGAA, critères 1.1 et 1.8 mis à jour).
- La carte kanban terminée pourra lier son premier fichier (carte simplifiée, PR suivante).
