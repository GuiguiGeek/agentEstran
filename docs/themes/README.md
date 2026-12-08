# Thèmes de l'interface

Toute l'apparence d'Estran vient de thèmes déclaratifs, vérifiés automatiquement pour
l'accessibilité (RGAA 4.1.2), et de réglages d'adaptation qui l'emportent toujours sur le thème.
Décision d'architecture : [ADR 0004](../adr/0004-systeme-de-themes.md).

## Commandes

```bash
uv run estran theme lister                      # thèmes disponibles
uv run estran theme verifier neon-nocturne      # contrôle d'accessibilité
uv run estran theme verifier ./mon-theme --corriger
uv run estran theme compiler --sortie estran.css  # selon config/interface.yaml
uv run estran theme apercu --sortie galerie.html  # galerie de tous les thèmes
```

## Thèmes livrés

| Thème | Mode | Inspiration |
| --- | --- | --- |
| Estran clair (`estran-clair`) | clair | thème de base, référence |
| Estran sombre (`estran-sombre`) | sombre | thème de base, référence |
| Borne d'arcade (`borne-arcade`) | sombre | jeux d'arcade 8 bits des années 80 |
| Terminal phosphore (`terminal-phosphore`) | sombre | terminaux cathodiques des années 80 |
| Néon nocturne (`neon-nocturne`) | sombre | science-fiction urbaine néon |
| Odyssée stellaire (`odyssee-stellaire`) | sombre | space opera |
| Case et bulle (`case-et-bulle`) | clair | bande dessinée imprimée |
| Laiton et vapeur (`laiton-et-vapeur`) | sombre | steampunk |

Chaque thème pop culture est une création originale : nom générique, couleurs choisies pour
Estran, polices système, motifs CSS abstraits, aucun son ni image. Sa revue d'originalité est
dans son `theme.json`.

## Créer un thème

Un thème est un dossier dont le nom est l'identifiant :

```
mon-theme/
  theme.json            manifeste
  jetons.tokens.json    jetons au format Design Tokens (DTCG 2025.10)
  assets/               polices, images, sons (facultatif, chacun déclaré)
```

`theme.json` :

```json
{
  "id": "mon-theme",
  "nom": "Mon thème",
  "mode": "sombre",
  "decorations": { "fond": "repeating-linear-gradient(45deg, rgb(255 255 255 / 0.03) 0 2px, transparent 2px 10px)" },
  "assets": [
    { "fichier": "assets/trame.svg", "nature": "image", "provenance": "Créé pour Estran",
      "licence": "CC-BY-4.0", "auteur": "Moi" }
  ]
}
```

Un thème hérite du thème de base de son mode (`estran-clair` ou `estran-sombre`) : il ne
redéfinit que ce qui change. `jetons.tokens.json` :

```json
{
  "couleur": {
    "$type": "color",
    "accent": { "$value": "#ff3cb4" },
    "focus": { "$value": "{couleur.lien}" }
  }
}
```

La liste complète des jetons et des paires de contraste vérifiées est dans
`src/estran/themes/contrat.py`. Chaque décoration est un calque de la propriété CSS
`background` (image et, si besoin, position et taille) ; elle est ignorée par les lecteurs
d'écran, désactivable, et masquée en contraste élevé et en couleurs forcées.

Où déposer un thème : dossier `themes/` des données d'Estran (versionné dans le dépôt d'état),
ou dans un plugin, via le point d'entrée `estran.themes` (fonction sans argument qui renvoie
le dossier contenant ses thèmes).

## Contrôle automatique

| Règle | Contrôle |
| --- | --- |
| THM-CONTRASTE | 4,5:1 pour tout texte (texte, atténué, lien, états) sur les trois fonds ; 3:1 pour accent, bordure des champs, focus et séries de graphique |
| THM-TAILLE | texte 16 px, petit texte 14 px, cible 24 px, interlignage 1,4 |
| THM-FOCUS | contour d'au moins 2 px, détaché de 2 px, style plein, double ou tirets |
| THM-GRAPHIQUE | écart perçu d'au moins 12 (OKLab) entre deux séries |
| THM-SECURITE | ni injection CSS ni ressource distante |
| THM-ANIMATION | avertissement au-delà de 500 ms |

Un thème non conforme est signalé, puis corrigé automatiquement au plus près de son intention
(luminosité ajustée, teinte conservée).

## Réglages d'adaptation

Dans `config/interface.yaml`, toujours prioritaires sur le thème : taille du texte jusqu'à
200 %, épaisseur et décalage du focus, curseur agrandi, interlignage, espacement des lettres,
des mots et des paragraphes, police pour la basse vision ou la dyslexie, contraste élevé
(niveau AAA), mode sombre à luminance réduite, animations et transparences réduites, palette
des graphiques pour la protanopie, la deutéranopie, la tritanopie ou l'achromatopsie,
décorations et sons (coupés par défaut).

Polices embarquées (ET-THM-06), servies par l'API locale : OpenDyslexic pour la dyslexie,
Atkinson Hyperlegible pour la basse vision, et Luciole dès que ses fichiers sont déposés dans
`src/estran/themes/polices/luciole/` (voir le `LISEZMOI.md` de ce dossier).

Les préférences du système sont suivies tant que le réglage vaut `systeme` : clair ou sombre,
contraste élevé, couleurs forcées de Windows, réduction des animations et des transparences.

Les graphiques ne reposent jamais sur la couleur seule : chaque série a aussi un motif et un
libellé, et un tableau de données accompagne chaque graphique (EF-ACC-05, EF-ACC-06).
