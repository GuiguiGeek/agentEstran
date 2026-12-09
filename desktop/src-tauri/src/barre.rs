//! Icône de la barre système (EF-GUI-01, ADR 0044) : état du cœur et des agents,
//! approbations en attente et alertes ouvertes, raccourcis vers l'interface.
//!
//! Les menus natifs sont lus par les lecteurs d'écran du système (Narrateur, VoiceOver,
//! Orca) ; chaque information est un libellé complet, sans icône seule ni couleur seule.
//! L'icône change (pastille) quand une approbation ou une alerte attend.

use std::collections::BTreeMap;

use tauri::image::Image;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIcon, TrayIconBuilder, TrayIconEvent};
use tauri::{App, AppHandle, Manager};
use tauri_plugin_notification::NotificationExt;

use crate::coeur::{self, Coeur, Statut};
use crate::fenetres;

pub struct Barre {
    icone: TrayIcon,
    etat: MenuItem<tauri::Wry>,
    agents: MenuItem<tauri::Wry>,
    approbations: MenuItem<tauri::Wry>,
    alertes: MenuItem<tauri::Wry>,
    normale: Image<'static>,
    attention: Image<'static>,
}

pub fn creer(app: &App) -> tauri::Result<()> {
    let ouvrir = MenuItem::with_id(app, "ouvrir", "Ouvrir Estran", true, None::<&str>)?;
    let etat = MenuItem::with_id(app, "etat", "Cœur : démarrage…", false, None::<&str>)?;
    let agents = MenuItem::with_id(app, "agents", "Agents : état inconnu", false, None::<&str>)?;
    let approbations = MenuItem::with_id(
        app,
        "approbations",
        "Aucune approbation en attente",
        true,
        None::<&str>,
    )?;
    let alertes = MenuItem::with_id(app, "alertes", "Aucune alerte ouverte", true, None::<&str>)?;
    let maj = MenuItem::with_id(
        app,
        "maj",
        "Rechercher une mise à jour…",
        true,
        None::<&str>,
    )?;
    let relancer = MenuItem::with_id(app, "relancer", "Relancer le cœur", true, None::<&str>)?;
    let desinstaller = MenuItem::with_id(
        app,
        "desinstaller",
        "Désinstaller Estran…",
        true,
        None::<&str>,
    )?;
    let quitter = MenuItem::with_id(app, "quitter", "Quitter Estran", true, None::<&str>)?;
    let menu = Menu::with_items(
        app,
        &[
            &ouvrir,
            &PredefinedMenuItem::separator(app)?,
            &etat,
            &agents,
            &approbations,
            &alertes,
            &PredefinedMenuItem::separator(app)?,
            &maj,
            &relancer,
            &desinstaller,
            &PredefinedMenuItem::separator(app)?,
            &quitter,
        ],
    )?;
    let normale = Image::from_bytes(include_bytes!("../icons/barre.png"))?.to_owned();
    let attention = Image::from_bytes(include_bytes!("../icons/barre-attention.png"))?.to_owned();
    let icone = TrayIconBuilder::with_id("estran")
        .icon(normale.clone())
        .tooltip("Estran : démarrage")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, evenement| match evenement.id().as_ref() {
            "ouvrir" => fenetres::montrer(app, None),
            "approbations" => fenetres::montrer(app, Some("/")),
            "alertes" => fenetres::montrer(app, Some("/alertes")),
            "maj" => {
                fenetres::ouvrir_page(app, "maj", "mises-a-jour.html", "Mises à jour d'Estran")
            }
            "relancer" => coeur::relancer(app),
            "desinstaller" => fenetres::ouvrir_page(
                app,
                "desinstaller",
                "desinstaller.html",
                "Désinstaller Estran",
            ),
            "quitter" => app.exit(0),
            _ => {}
        })
        .on_tray_icon_event(|icone, evenement| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = evenement
            {
                fenetres::montrer(icone.app_handle(), None);
            }
        })
        .build(app)?;
    app.manage(Barre {
        icone,
        etat,
        agents,
        approbations,
        alertes,
        normale,
        attention,
    });
    Ok(())
}

fn libelle_etat(etat: &str) -> &str {
    match etat {
        "actif" => "au travail",
        "inactif" => "en attente de travail",
        "suspendu" => "suspendu",
        "demarrage" => "en démarrage",
        "redemarrage" => "en redémarrage",
        "arret" => "en arrêt",
        "arrete" => "arrêté",
        _ => "état inconnu",
    }
}

/// « 3 agents : au travail 2, suspendu 1 » (sans accord à deviner).
pub fn resumer_agents(agents: &[coeur::Agent]) -> String {
    if agents.is_empty() {
        return "Aucun agent".into();
    }
    let mut par_etat: BTreeMap<&str, usize> = BTreeMap::new();
    for agent in agents {
        *par_etat.entry(libelle_etat(&agent.etat)).or_default() += 1;
    }
    let details: Vec<String> = par_etat.iter().map(|(e, n)| format!("{e} {n}")).collect();
    let total = agents.len();
    let nom = if total > 1 { "agents" } else { "agent" };
    format!("{total} {nom} : {}", details.join(", "))
}

pub fn compter(n: u32, singulier: &str, pluriel: &str, aucun: &str) -> String {
    match n {
        0 => aucun.into(),
        1 => format!("1 {singulier}"),
        _ => format!("{n} {pluriel}"),
    }
}

pub fn mettre_a_jour(app: &AppHandle) {
    let Some(barre) = app.try_state::<Barre>() else {
        return;
    };
    let coeur = app.state::<Coeur>();
    let statut = coeur.statut();
    let resume = coeur
        .resume()
        .filter(|_| matches!(statut, Statut::Pret { .. }));
    let etat = match &statut {
        Statut::Demarrage { .. } => "Cœur : démarrage…".to_string(),
        Statut::Pret { externe: true, .. } => "Cœur : prêt (service du système)".to_string(),
        Statut::Pret { .. } => "Cœur : prêt".to_string(),
        Statut::Injoignable { depuis_s } => format!("Cœur : ne répond plus depuis {depuis_s} s"),
        Statut::Redemarrage { dans_s, .. } => format!("Cœur : redémarrage dans {dans_s} s"),
        Statut::Erreur { .. } => "Cœur : arrêté après une erreur".to_string(),
        Statut::Arret => "Cœur : arrêté".to_string(),
    };
    let (agents, approbations, alertes) = match &resume {
        Some(r) => (
            resumer_agents(&r.agents),
            compter(
                r.approbations_en_attente,
                "approbation en attente",
                "approbations en attente",
                "Aucune approbation en attente",
            ),
            compter(
                r.alertes_ouvertes,
                "alerte ouverte",
                "alertes ouvertes",
                "Aucune alerte ouverte",
            ),
        ),
        None => (
            "Agents : état inconnu".to_string(),
            "Approbations : état inconnu".to_string(),
            "Alertes : état inconnu".to_string(),
        ),
    };
    let _ = barre.etat.set_text(&etat);
    let _ = barre.agents.set_text(format!("Agents : {agents}"));
    let _ = barre.approbations.set_text(&approbations);
    let _ = barre.alertes.set_text(&alertes);
    let attention = matches!(statut, Statut::Erreur { .. } | Statut::Injoignable { .. })
        || resume
            .as_ref()
            .map(|r| r.approbations_en_attente > 0 || r.alertes_ouvertes > 0)
            .unwrap_or(false);
    let image = if attention {
        barre.attention.clone()
    } else {
        barre.normale.clone()
    };
    let _ = barre.icone.set_icon(Some(image));
    let infobulle = match &resume {
        Some(_) => format!("Estran : {agents} ; {approbations} ; {alertes}"),
        None => format!("Estran : {etat}"),
    };
    let _ = barre.icone.set_tooltip(Some(infobulle));
}

pub fn notifier_approbations(app: &AppHandle, nombre: u32) {
    let corps = compter(nombre, "approbation attend", "approbations attendent", "");
    let _ = app
        .notification()
        .builder()
        .title("Estran : approbation demandée")
        .body(format!("{corps} votre décision."))
        .show();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resume_des_agents_sans_accord_a_deviner() {
        let agents = vec![
            coeur::Agent {
                nom: "a".into(),
                etat: "actif".into(),
            },
            coeur::Agent {
                nom: "b".into(),
                etat: "actif".into(),
            },
            coeur::Agent {
                nom: "c".into(),
                etat: "suspendu".into(),
            },
        ];
        assert_eq!(
            resumer_agents(&agents),
            "3 agents : au travail 2, suspendu 1"
        );
        assert_eq!(resumer_agents(&[]), "Aucun agent");
    }

    #[test]
    fn comptes_au_singulier_et_au_pluriel() {
        assert_eq!(compter(0, "x", "xs", "aucun"), "aucun");
        assert_eq!(
            compter(1, "alerte ouverte", "alertes ouvertes", ""),
            "1 alerte ouverte"
        );
        assert_eq!(
            compter(4, "alerte ouverte", "alertes ouvertes", ""),
            "4 alertes ouvertes"
        );
    }
}
