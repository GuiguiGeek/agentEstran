# Joindre Estran depuis le téléphone

Estran n'écoute que sur la machine où il tourne. Pour l'utiliser depuis un téléphone, où que
vous soyez, il passe par **Tailscale** : un réseau privé chiffré entre vos appareils (votre
« tailnet »). Rien n'est ouvert sur Internet : seuls vos appareils connectés à Tailscale
joignent l'adresse, et Estran demande toujours son mot de passe (ou une clé d'accès).

Choix et garde-fous : [ADR 0097](adr/0097-acces-telephone-tailscale-et-application-installable.md).

## Ce qu'il faut

- Un compte Tailscale (l'offre personnelle gratuite suffit).
- Tailscale installé sur la machine d'Estran et sur le téléphone, connectés au même compte.
- Le mot de passe de l'interface d'Estran déjà créé.

## Pas à pas (interface)

Sur la machine d'Estran, ouvrez **Paramètres et technique > Accès depuis le téléphone** :

1. **Installer Tailscale** : lien vers la page de téléchargement si la commande `tailscale`
   est introuvable.
2. **Connecter cette machine au tailnet** : « Obtenir le lien de connexion » donne un lien et
   un QR code ; ouvrez-le sur n'importe quel appareil et validez. La page se met à jour seule.
3. **Activer les certificats HTTPS** : dans la console Tailscale, page DNS, activez MagicDNS
   puis « HTTPS Certificates » (une fois pour tout le tailnet).
4. **Protéger l'interface** : l'authentification doit être active et le mot de passe créé.
5. **Publier l'interface dans le tailnet** : Estran lance `tailscale serve` et affiche
   l'adresse `https://<machine>.<tailnet>.ts.net/` avec son QR code.
6. **Installer l'application** : sur le téléphone (Tailscale connecté), scannez le QR code,
   connectez-vous, puis
   - Android (Chrome) : menu ⋮, « Installer l'application » ;
   - iPhone (Safari) : Partager, « Sur l'écran d'accueil ».

   Ajoutez ensuite une clé d'accès depuis le téléphone (Configuration, Clés d'accès) pour ne
   plus taper le mot de passe.

« Retirer l'accès depuis le téléphone » éteint la publication. Estran ne retire que ce qu'il a
publié lui-même.

## Machine sans écran (Pi, serveur)

```sh
uv run estran telephone etat        # étapes faites ou à faire
uv run estran telephone connecter   # lien et QR code de connexion dans le terminal
uv run estran telephone activer     # publie l'interface (Estran doit tourner)
uv run estran telephone retirer
```

## Restreindre à certains comptes Tailscale

Si d'autres personnes partagent votre tailnet, limitez l'accès à vos comptes dans
`config/estran.yaml` :

```yaml
api:
  telephone_comptes: ["vous@exemple.fr"]
```

## En cas de problème

- **« Le service Tailscale refuse les commandes de ce compte » (Linux)** : autorisez une fois
  le compte qui fait tourner Estran : `sudo tailscale set --operator=$USER`.
- **« publie déjà autre chose »** : une autre application utilise la publication HTTPS de la
  machine. Estran ne la remplace pas ; retirez-la vous-même si elle ne sert plus
  (`tailscale serve --https=443 off`).
- **Funnel ouvert** : `tailscale funnel` rend l'adresse joignable depuis Internet. Estran
  refuse alors de publier et rejette toute requête venue d'Internet ; fermez-le
  (`tailscale funnel --https=443 off`).
- **« Estran est injoignable » sur le téléphone** : Tailscale est-il connecté sur le
  téléphone et sur la machine, et Estran tourne-t-il ?
