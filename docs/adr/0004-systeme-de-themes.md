# ADR 0004 : système de thèmes accessibles

- Statut : proposée
- Date : 2026-12-08

## Contexte

Les spécifications fonctionnelles (11.3 et 11.4) et techniques (11.2) demandent une apparence
entièrement paramétrable par thèmes déclaratifs, des réglages d'adaptation visuelle toujours
prioritaires, la conformité RGAA 4.1.2 de chaque thème, des palettes adaptées aux daltonismes et
des thèmes d'inspiration pop culture entièrement originaux. L'interface web (React) n'existe pas
encore : elle arrive à l'étape 1.8.

## Décision

1. **Moteur en Python, dans `src/estran/themes/`.** Le validateur doit tourner côté serveur
   (import d'un thème depuis l'interface, contrôle en CI) ; le compilateur produit la feuille de
   propriétés CSS que l'API servira à l'interface. Aucune dépendance ajoutée : contrastes,
   OKLab/OKLCH et simulation des daltonismes sont calculés en Python pur.
2. **Format Design Tokens (DTCG 2025.10).** Un thème = un dossier avec `theme.json`
   (manifeste) et `jetons.tokens.json`. Couleurs au format officiel `colorSpace`/`components`
   avec `hex` ; la forme courte `"#rrggbb"` reste acceptée pour l'écriture à la main.
3. **Contrat de jetons sémantiques** (`contrat.py`) : 53 jetons obligatoires et la liste des
   paires de contraste à tenir. Les composants n'utilisent que ces jetons (ET-THM-02) ; un
   thème se vérifie donc une fois pour toutes, sans connaître les écrans.
4. **Trois couches** : thème de base, thème choisi (qui hérite de la base), réglages
   d'adaptation. Les préférences du système passent par les requêtes média ; un réglage
   explicite de l'utilisateur l'emporte sur le système.
5. **Correction automatique** (EF-THM-06) : pour un contraste en échec, la luminosité OKLCH
   de l'avant-plan est ajustée au plus près, teinte et chroma conservées ; les tailles sont
   remontées au minimum. Le compilateur applique toujours ces corrections.
6. **Focus détaché** : le contour de focus est décalé d'au moins 2 px, il se dessine sur le
   fond de la page ; son contraste est vérifié contre les trois fonds, pas contre l'accent.
7. **Sûreté** : un thème importé ne peut ni injecter de CSS (`;`, `{`, `}`, `@import`…) ni
   charger de ressource distante (`url()` limité au dossier `assets/` du thème).
8. **Originalité** : chaque thème pop culture porte sa revue d'originalité dans son manifeste,
   n'utilise que des polices système ou génériques et des motifs CSS abstraits, sans image ni
   son. Un test refuse en plus une liste de noms d'œuvres et de marques connus.

## Conséquences

- L'interface (étape 1.8) consomme `--estran-*` et lance axe-core sur chaque thème (ET-ACC-02).
- Les polices Luciole (basse vision) et OpenDyslexic (dyslexie), sous licence libre, seront
  embarquées avec l'interface (ET-THM-06) ; d'ici là, les piles de polices retombent sur une
  police système.
- L'éditeur de thème avec aperçu en direct (EF-THM-02) et les réglages au premier écran de
  l'installateur (EF-THM-11) s'appuieront sur ce moteur au lot 5.
