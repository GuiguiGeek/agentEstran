# Luciole

Luciole est la police de référence d'Estran pour la basse vision (ET-THM-06). Elle a été
conçue par Laurent Bourcellier et Jonathan Perez pour le Centre technique régional pour la
déficience visuelle, et elle est publiée sous licence Creative Commons Attribution 4.0
(CC BY 4.0).

Ses fichiers ne sont pas encore dans le dépôt : l'environnement de développement n'a pas pu
joindre le site officiel. Pour l'ajouter :

1. télécharger l'archive sur <https://www.luciole-vision.com/> ;
2. copier dans ce dossier `Luciole-Regular.ttf`, `Luciole-Bold.ttf`,
   `Luciole-Regular-Italic.ttf` et `Luciole-Bold-Italic.ttf` (ou les mêmes noms en `.woff2`),
   avec le fichier de licence de l'archive ;
3. valider : `uv run pytest tests/api -k polices`.

Tant que ces fichiers manquent, le réglage « Police : lisibilité » utilise Atkinson
Hyperlegible, embarquée elle aussi.

Attribution exigée par la licence : « Luciole © Laurent Bourcellier & Jonathan Perez »,
rappelée dans la page « Apparence » de l'interface.
