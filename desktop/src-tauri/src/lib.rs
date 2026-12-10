//! Application de bureau d'Estran (EF-GUI-01, ET-PLT-02 ; ADR 0044, 0045).

mod barre;
mod coeur;
mod desinstallation;
mod fenetres;
mod journal;
mod maj;

use std::time::Duration;

use tauri::{RunEvent, WindowEvent};

pub fn run() {
    journal::installer_crochet_panique();
    journal::info(&format!(
        "Application de bureau {} lancée",
        env!("CARGO_PKG_VERSION")
    ));
    let application = tauri::Builder::default()
        // Un second lancement ramène la fenêtre existante au lieu d'ouvrir un second cœur.
        .plugin(tauri_plugin_single_instance::init(
            |app, _arguments, _dossier| {
                fenetres::montrer(app, None);
            },
        ))
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_notification::init())
        .manage(coeur::Coeur::default())
        .invoke_handler(tauri::generate_handler![
            coeur::statut_coeur,
            coeur::relancer_coeur,
            coeur::ouvrir_journal,
            maj::infos_maj,
            maj::verifier_maj,
            maj::installer_maj,
            maj::revenir_version,
            desinstallation::infos_desinstallation,
            desinstallation::exporter_donnees,
            desinstallation::lancer_desinstallation,
        ])
        .setup(|app| {
            barre::creer(app)?;
            fenetres::creer_principale(app.handle())?;
            coeur::demarrer(app.handle().clone());
            Ok(())
        })
        .on_window_event(|fenetre, evenement| {
            // Fermer la fenêtre principale la cache : Estran continue dans la barre système.
            if let WindowEvent::CloseRequested { api, .. } = evenement {
                if fenetre.label() == fenetres::PRINCIPAL {
                    api.prevent_close();
                    let _ = fenetre.hide();
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("démarrage de l'application de bureau impossible");

    application.run(|app, evenement| match evenement {
        // Plus aucune fenêtre visible n'est pas une raison de quitter : la barre reste.
        RunEvent::ExitRequested {
            code: None, api, ..
        } => api.prevent_exit(),
        RunEvent::Exit => coeur::arreter(app, false, Duration::from_secs(15)),
        _ => {}
    });
}
