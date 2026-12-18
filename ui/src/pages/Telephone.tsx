// Page « Accès depuis le téléphone » (ADR 0097) : assistant en étapes pour joindre Estran depuis
// un téléphone par Tailscale, en HTTPS et dans le tailnet seulement, puis l'installer comme une
// application. Les réglages ne se font que depuis la machine d'Estran.

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Button } from "react-aria-components";
import { telephone } from "../api";
import type { EtapeTelephone, EtatTelephone } from "../api";
import { MessageErreur } from "../composants/Erreur";

const TITRES: Record<EtapeTelephone["id"], string> = {
  installer: "Installer Tailscale",
  connecter: "Connecter cette machine au tailnet",
  https: "Activer les certificats HTTPS",
  securite: "Protéger l'interface",
  publier: "Publier l'interface dans le tailnet",
};

function Statut({ fait }: { fait: boolean }) {
  return <span className={fait ? "pastille succes" : "pastille attenue"}>{fait ? "Fait" : "À faire"}</span>;
}

function LienExterne({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer">
      {children}
      <span className="visuellement-cache"> (nouvel onglet)</span>
    </a>
  );
}

function Qr({ cible, texte, version }: { cible: "adresse" | "connexion"; texte: string; version: number }) {
  return (
    <figure className="qr-telephone">
      <img
        src={`/api/telephone/qr.svg?cible=${cible}&v=${version}`}
        alt={`QR code de ${texte}`}
        width={200}
        height={200}
      />
      <figcaption className="petit">
        Scannez-le avec l'appareil photo du téléphone, ou ouvrez : <code>{texte}</code>
      </figcaption>
    </figure>
  );
}

export function PageTelephone() {
  const [etat, setEtat] = useState<EtatTelephone | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [enCours, setEnCours] = useState<string | null>(null);
  const [annonce, setAnnonce] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const zoneAnnonce = useRef<HTMLParagraphElement>(null);

  const charger = useCallback(() => {
    telephone
      .etat()
      .then((e) => {
        setEtat(e);
        setVersion((v) => v + 1);
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);

  useEffect(charger, [charger]);

  // Pendant la connexion au tailnet, l'état est relu toutes les 5 s jusqu'à ce qu'elle aboutisse.
  const attendConnexion = etat?.tailscale.etat === "connexion" && Boolean(etat.tailscale.lien_connexion);
  useEffect(() => {
    if (!attendConnexion) return undefined;
    const minuterie = window.setInterval(charger, 5000);
    return () => window.clearInterval(minuterie);
  }, [attendConnexion, charger]);

  async function agir(nom: string, action: () => Promise<unknown>, succes: string) {
    setEnCours(nom);
    setErreur(null);
    setAnnonce(null);
    try {
      await action();
      setAnnonce(succes);
      window.setTimeout(() => zoneAnnonce.current?.focus(), 0);
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(null);
      charger();
    }
  }

  if (!etat) {
    return (
      <>
        <Introduction />
        {erreur ? <MessageErreur message={erreur} /> : <p>Lecture de l'état de Tailscale…</p>}
      </>
    );
  }

  const ts = etat.tailscale;
  const pub = etat.publication;
  const fait = Object.fromEntries(etat.etapes.map((e) => [e.id, e.fait])) as Record<EtapeTelephone["id"], boolean>;
  const modifiable = etat.depuis_la_machine;
  const occupe = enCours !== null;

  function contenu(id: EtapeTelephone["id"]): ReactNode {
    switch (id) {
      case "installer":
        return fait.installer ? (
          <p>Tailscale est installé sur cette machine.</p>
        ) : (
          <p>
            Installez Tailscale sur la machine d'Estran depuis <LienExterne href={etat!.liens.telechargement}>tailscale.com/download</LienExterne>,
            puis revenez ici. Installez aussi l'application Tailscale sur le téléphone (App Store ou Google Play) et
            connectez-la avec le même compte.
          </p>
        );
      case "connecter":
        if (fait.connecter) {
          return (
            <p>
              Connectée{ts.tailnet ? ` au tailnet ${ts.tailnet}` : ""} sous le nom <code>{ts.nom}</code>.
            </p>
          );
        }
        if (!ts.installe) return <p>Après l'installation.</p>;
        return (
          <>
            {ts.etat === "injoignable" ? (
              <div className="message alerte">
                <p>Le service Tailscale ne répond pas sur cette machine.</p>
                <p className="petit">
                  Démarrez l'application Tailscale. Sous Linux, si l'accès est refusé, autorisez ce compte une fois :{" "}
                  <code>sudo tailscale set --operator=$USER</code>
                </p>
                {ts.detail ? <p className="petit"><code className="detail-technique">{ts.detail}</code></p> : null}
              </div>
            ) : (
              <p>La machine doit rejoindre votre réseau Tailscale (« tailnet »). Le lien s'ouvre sur n'importe quel appareil.</p>
            )}
            {ts.lien_connexion ? (
              <>
                <p>
                  Ouvrez <LienExterne href={ts.lien_connexion}>le lien de connexion</LienExterne> et validez. Cette page se
                  met à jour toute seule.
                </p>
                <Qr cible="connexion" texte={ts.lien_connexion} version={version} />
              </>
            ) : (
              <Button
                className="bouton"
                isDisabled={!modifiable || occupe}
                onPress={() => agir("connecter", telephone.connecter, "Lien de connexion obtenu : ouvrez-le pour valider.")}
              >
                {enCours === "connecter" ? "Demande du lien…" : "Obtenir le lien de connexion"}
              </Button>
            )}
          </>
        );
      case "https":
        if (fait.https) return <p>Le tailnet délivre un certificat reconnu pour <code>{ts.nom}</code>.</p>;
        if (!fait.connecter) return <p>Après la connexion de la machine.</p>;
        return (
          <>
            <p>
              Dans la <LienExterne href={etat!.liens.admin_dns}>console Tailscale, page DNS</LienExterne>, activez MagicDNS
              puis « HTTPS Certificates ».
            </p>
            <Button className="bouton secondaire petit-bouton" onPress={charger}>
              Vérifier de nouveau
            </Button>
          </>
        );
      case "securite":
        return fait.securite ? (
          <p>Le mot de passe d'Estran sera demandé sur chaque appareil (ou une clé d'accès).</p>
        ) : (
          <div className="message alerte">
            <p>{etat!.securite.raison}</p>
          </div>
        );
      case "publier":
        return (
          <>
            <p className="petit">
              Publication par <code>tailscale serve</code> : seuls les appareils de votre tailnet joignent cette adresse.
              Estran n'utilise jamais <code>tailscale funnel</code>, qui l'ouvrirait à tout Internet.
            </p>
            {pub.funnel ? (
              <div className="message erreur" role="alert">
                <p>
                  Une publication sur Internet (Tailscale Funnel) est ouverte sur cette adresse. Estran refuse toute requête
                  qui en vient ; fermez-la avec <code>tailscale funnel --https=443 off</code>.
                </p>
              </div>
            ) : null}
            {pub.occupee && !pub.active ? (
              <div className="message alerte">
                <p>
                  La publication HTTPS de cette machine sert déjà autre chose ({pub.cible_actuelle}). Estran ne la remplace pas.
                </p>
              </div>
            ) : null}
            {pub.active && pub.url ? (
              <>
                <p>
                  Estran est joignable depuis vos appareils Tailscale à l'adresse <a href={pub.url}>{pub.url}</a>.
                </p>
                {pub.a_jour === false ? (
                  <div className="message alerte">
                    <p>La publication ne pointe plus vers cette interface (port changé ou modifiée hors d'Estran).</p>
                  </div>
                ) : null}
                <Qr cible="adresse" texte={pub.url} version={version} />
                <div className="actions">
                  {pub.a_jour === false ? (
                    <Button
                      className="bouton"
                      isDisabled={!modifiable || occupe}
                      onPress={() => agir("publier", telephone.publier, "Publication mise à jour.")}
                    >
                      Mettre à jour la publication
                    </Button>
                  ) : null}
                  <Button
                    className="bouton secondaire"
                    isDisabled={!modifiable || occupe}
                    onPress={() =>
                      agir("retirer", async () => {
                        const r = await telephone.retirer();
                        if (r.laissee) throw new Error("La publication a été modifiée hors d'Estran : elle est laissée en place.");
                      }, "Accès depuis le téléphone retiré.")
                    }
                  >
                    {enCours === "retirer" ? "Retrait…" : "Retirer l'accès depuis le téléphone"}
                  </Button>
                </div>
              </>
            ) : (
              <Button
                className="bouton"
                isDisabled={!modifiable || occupe || !(fait.connecter && fait.https && fait.securite)}
                onPress={() => agir("publier", telephone.publier, "Interface publiée dans le tailnet.")}
              >
                {enCours === "publier" ? "Publication…" : "Publier l'interface dans le tailnet"}
              </Button>
            )}
          </>
        );
    }
  }

  return (
    <>
      <Introduction />
      {!modifiable ? (
        <p className="message info">Vous consultez cette page depuis un autre appareil : les réglages se font sur la machine d'Estran.</p>
      ) : null}
      <MessageErreur message={erreur} />
      {annonce ? (
        <p className="message succes" role="status" ref={zoneAnnonce} tabIndex={-1}>
          {annonce}
        </p>
      ) : null}
      <ol className="etapes-telephone">
        {etat.etapes.map((e, i) => (
          <li key={e.id} className="carte-surface" aria-labelledby={`etape-${e.id}`}>
            <h2 id={`etape-${e.id}`}>
              {i + 1}. {TITRES[e.id]} <Statut fait={e.fait} />
            </h2>
            {contenu(e.id)}
          </li>
        ))}
        <li className="carte-surface" aria-labelledby="etape-installer-appli">
          <h2 id="etape-installer-appli">6. Installer Estran sur le téléphone</h2>
          <p>Ouvrez l'adresse sur le téléphone (Tailscale connecté), connectez-vous, puis :</p>
          <ul>
            <li>
              <strong>Android (Chrome)</strong> : menu ⋮, puis « Installer l'application » ou « Ajouter à l'écran d'accueil ».
            </li>
            <li>
              <strong>iPhone (Safari)</strong> : bouton Partager, puis « Sur l'écran d'accueil ».
            </li>
          </ul>
          <p className="petit">
            Pour ne plus taper le mot de passe, ajoutez une clé d'accès depuis le téléphone dans{" "}
            <a href="#/configuration">Configuration, Clés d'accès</a> : le certificat HTTPS du tailnet le permet.
          </p>
        </li>
      </ol>
    </>
  );
}

function Introduction() {
  return (
    <p>
      Joignez Estran depuis votre téléphone, où que vous soyez, sans l'ouvrir à Internet : par Tailscale, un réseau privé
      entre vos appareils, en HTTPS, avec le mot de passe d'Estran.
    </p>
  );
}
