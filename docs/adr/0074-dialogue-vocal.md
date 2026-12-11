# ADR 0074 : dialogue vocal, dictée locale et lecture par les voix du système

- Statut : proposée
- Date : 2026-12-11

## Contexte

Guillaume veut pouvoir parler à Estran au lieu d'écrire, et écouter la réponse « comme un
dialogue ». Contraintes : gratuit, local de préférence, et fonctionnel dans la fenêtre de
bureau Tauri sous Windows, c'est-à-dire WebView2.

Constats (décembre 2026) :

- la **lecture** (`speechSynthesis`) est disponible dans Chromium, Edge et WebView2 et
  utilise les voix installées sur le système (voix Windows, locales) ;
- la **reconnaissance** du navigateur (`SpeechRecognition`) n'est pas fiable hors de Chrome :
  Edge et WebView2 exposent l'objet mais échouent souvent (« language-not-supported »), et
  Chrome envoie le son aux serveurs de Google sauf en mode local (`processLocally`), encore
  récent ;
- un **serveur Whisper local** (whisper.cpp, `whisper-server`) est gratuit, tourne sur le
  processeur (modèle `small` adapté au français) et s'installe à part, comme Ollama ou
  llama.cpp pour les modèles (ADR 0055).

## Décision

1. **Lecture** par `speechSynthesis` : bouton « Écouter la réponse » sous chaque réponse, et
   mode conversation qui lit d'office. Voix et vitesse réglables, voix locale préférée.
2. **Dictée** par le micro (`getUserMedia` + `MediaRecorder`) ; l'interface convertit
   l'enregistrement en WAV 16 kHz mono, puis `POST /api/voix/transcrire` le relaie au serveur
   réglé (`whisper.cpp` `/inference`, ou API compatible OpenAI
   `/v1/audio/transcriptions`, par exemple Speaches ou LocalAI). L'audio n'est jamais gardé.
3. **Repli** sur la reconnaissance du navigateur, en mode local quand il le propose, si aucun
   serveur n'est réglé ; la page Apparence dit quel mode est actif et prévient qu'un
   navigateur peut envoyer le son à son éditeur. Sans l'un ni l'autre, le bouton « Dicter »
   n'apparaît pas.
4. **Réglages** dans la section `voix` d'`interface.yaml` (relue à chaud) : adresse et format
   du serveur, langue, lecture automatique, voix, vitesse ; page Apparence > Voix.
5. **Mode conversation** : la demande dictée part dès la fin de la dictée et la réponse est
   lue (réponse, agent proposé, actions faisables). Rien n'est exécuté sans validation
   (ADR 0073) : la validation reste un clic.

## Conséquences

- Aucune dépendance Python nouvelle ; un serveur Whisper local à installer pour une dictée
  privée et fiable, en particulier dans la fenêtre de bureau.
- À vérifier sur le poste Windows de Guillaume : autorisation du micro dans WebView2 et voix
  françaises installées (Paramètres > Heure et langue > Voix).
