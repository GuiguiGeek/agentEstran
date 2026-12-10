//! Fenêtres de l'application (EF-GUI-01, ADR 0044).
//!
//! - « principal » : la page de chargement livrée avec l'application tant que le cœur n'est
//!   pas prêt, puis l'interface web du cœur (http://localhost:<port>/), la même que dans un
//!   navigateur (ET-UI-01). Le nom « localhost » plutôt que 127.0.0.1 : les clés d'accès
//!   (WebAuthn) refusent une adresse IP (ADR 0053). Si le cœur tombe, la fenêtre revient à la page de chargement, qui
//!   explique l'état et propose de relancer.
//! - « maj » et « desinstaller » : pages locales des mises à jour et de la désinstallation.
//!
//! Seules les pages livrées avec l'application peuvent appeler ses commandes : l'interface du
//! cœur n'a aucune permission, et chaque commande vérifie l'origine de l'appel.
//! Les liens vers l'extérieur s'ouvrent dans le navigateur par défaut.

use tauri::{AppHandle, Manager, Url, WebviewUrl, WebviewWindowBuilder};

use crate::coeur::{Coeur, Statut};

pub const PRINCIPAL: &str = "principal";

pub fn est_locale(url: &Url) -> bool {
    url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost")
}

pub fn est_coeur(url: &Url) -> bool {
    url.scheme() == "http"
        && matches!(
            url.host_str(),
            Some("127.0.0.1") | Some("localhost") | Some("[::1]")
        )
}

/// Adresse de l'interface pour la fenêtre : même port, nom « localhost » (clés d'accès).
pub fn adresse_fenetre(url: &str) -> Option<Url> {
    let mut cible = Url::parse(url).ok()?;
    if matches!(cible.host_str(), Some("127.0.0.1") | Some("[::1]")) {
        let _ = cible.set_host(Some("localhost"));
    }
    Some(cible)
}

/// Refuse un appel de commande qui ne vient pas d'une page livrée avec l'application.
pub fn verifier_origine(webview: &tauri::Webview) -> Result<(), String> {
    match webview.url() {
        Ok(url) if est_locale(&url) => Ok(()),
        _ => Err("Commande réservée aux pages de l'application.".into()),
    }
}

fn naviguer_ou_ouvrir(url: &Url) -> bool {
    if est_locale(url) || est_coeur(url) || url.scheme() == "about" {
        return true;
    }
    if matches!(url.scheme(), "http" | "https" | "mailto") {
        let _ = tauri_plugin_opener::open_url(url.as_str(), None::<&str>);
    }
    false
}

pub fn creer_principale(app: &AppHandle) -> tauri::Result<()> {
    WebviewWindowBuilder::new(app, PRINCIPAL, WebviewUrl::App("chargement.html".into()))
        .title("Estran")
        .inner_size(1280.0, 840.0)
        .min_inner_size(400.0, 480.0)
        .on_navigation(naviguer_ou_ouvrir)
        .build()?;
    Ok(())
}

/// Fenêtre locale secondaire (mises à jour, désinstallation), créée ou ramenée devant.
pub fn ouvrir_page(app: &AppHandle, etiquette: &str, page: &str, titre: &str) {
    if let Some(fenetre) = app.get_webview_window(etiquette) {
        let _ = fenetre.show();
        let _ = fenetre.unminimize();
        let _ = fenetre.set_focus();
        return;
    }
    let _ = WebviewWindowBuilder::new(app, etiquette, WebviewUrl::App(page.into()))
        .title(titre)
        .inner_size(640.0, 620.0)
        .min_inner_size(360.0, 420.0)
        .on_navigation(naviguer_ou_ouvrir)
        .build();
}

/// Montre la fenêtre principale ; `fragment` (« /alertes ») ouvre une page de l'interface.
pub fn montrer(app: &AppHandle, fragment: Option<&str>) {
    let Some(fenetre) = app.get_webview_window(PRINCIPAL) else {
        let _ = creer_principale(app);
        return;
    };
    if let (Some(fragment), Statut::Pret { url, .. }) = (fragment, app.state::<Coeur>().statut()) {
        if let Some(mut cible) = adresse_fenetre(&url) {
            cible.set_fragment(Some(fragment));
            let _ = fenetre.navigate(cible);
        }
    }
    let _ = fenetre.show();
    let _ = fenetre.unminimize();
    let _ = fenetre.set_focus();
}

/// La fenêtre principale suit l'état du cœur : interface quand il est prêt, page de
/// chargement sinon.
pub fn suivre_statut(app: &AppHandle, statut: &Statut) {
    let Some(fenetre) = app.get_webview_window(PRINCIPAL) else {
        return;
    };
    let Ok(actuelle) = fenetre.url() else {
        return;
    };
    match statut {
        Statut::Pret { url, .. } => {
            let deja = adresse_fenetre(url)
                .map(|cible| actuelle.origin() == cible.origin())
                .unwrap_or(false);
            if !deja {
                if let Some(cible) = adresse_fenetre(url) {
                    let _ = fenetre.navigate(cible);
                }
            }
        }
        Statut::Demarrage { .. } | Statut::Redemarrage { .. } | Statut::Erreur { .. } => {
            if est_coeur(&actuelle) {
                retour_chargement(app);
            }
        }
        Statut::Injoignable { .. } | Statut::Arret => {}
    }
}

fn retour_chargement(app: &AppHandle) {
    let Some(fenetre) = app.get_webview_window(PRINCIPAL) else {
        return;
    };
    // Même schéma que les pages livrées : tauri://localhost (macOS, Linux) ou
    // http://tauri.localhost (Windows).
    let base = if cfg!(windows) {
        "http://tauri.localhost/"
    } else {
        "tauri://localhost/"
    };
    if let Ok(url) = Url::parse(base).and_then(|b| b.join("chargement.html")) {
        let _ = fenetre.navigate(url);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn la_fenetre_ouvre_l_interface_sous_le_nom_localhost() {
        let url = adresse_fenetre("http://127.0.0.1:8765/").unwrap();
        assert_eq!(url.as_str(), "http://localhost:8765/");
        assert!(est_coeur(&url));
        let deja = adresse_fenetre("http://localhost:8800/").unwrap();
        assert_eq!(deja.as_str(), "http://localhost:8800/");
    }
}
