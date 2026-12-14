//! Désinstallation (EF-INS-08 ; ADR 0045) : les données sont toujours conservées, et la
//! personne peut les exporter avant de retirer l'application.
//!
//! - Windows : le programme de désinstallation NSIS pose aussi la question (windows/hooks.nsh) ;
//!   depuis l'application, on le lance avec `/DONNEES_TRAITEES` pour ne pas la reposer.
//! - macOS : l'application est mise à la corbeille par le Finder.
//! - Linux : paquet .deb ou .rpm retiré par `pkexec` (fenêtre d'authentification du système),
//!   ou fichier AppImage supprimé.

use std::path::PathBuf;
use std::process::Command;
use std::time::Duration;

use serde::Serialize;
use tauri::{AppHandle, Manager};

use crate::coeur::{self, Coeur};
use crate::fenetres;

#[derive(Serialize, Clone, Debug, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum Methode {
    Windows,
    Macos,
    Deb,
    Rpm,
    Appimage,
    Inconnue,
}

#[derive(Serialize)]
pub struct InfosDesinstallation {
    methode: Methode,
    donnees: Option<String>,
    configuration: Option<String>,
    commande: Option<String>,
    paquet: String,
}

const PAQUET: &str = "estran";

fn executable_application() -> Option<PathBuf> {
    std::env::current_exe().ok()
}

pub fn methode() -> Methode {
    if cfg!(windows) {
        return Methode::Windows;
    }
    if cfg!(target_os = "macos") {
        return Methode::Macos;
    }
    if std::env::var_os("APPIMAGE").is_some() {
        return Methode::Appimage;
    }
    if std::path::Path::new(&format!("/var/lib/dpkg/info/{PAQUET}.list")).exists() {
        return Methode::Deb;
    }
    let rpm = Command::new("rpm").args(["-q", PAQUET]).output();
    if rpm.map(|s| s.status.success()).unwrap_or(false) {
        return Methode::Rpm;
    }
    Methode::Inconnue
}

fn commande_manuelle(methode: &Methode) -> Option<String> {
    match methode {
        Methode::Deb => Some(format!("sudo apt remove {PAQUET}")),
        Methode::Rpm => Some(format!("sudo dnf remove {PAQUET}")),
        Methode::Appimage => std::env::var("APPIMAGE")
            .ok()
            .map(|f| format!("rm \"{f}\"")),
        _ => None,
    }
}

#[tauri::command]
pub fn infos_desinstallation(
    app: AppHandle,
    webview: tauri::Webview,
) -> Result<InfosDesinstallation, String> {
    fenetres::verifier_origine(&webview)?;
    let chemins = app.state::<Coeur>().chemins();
    let methode = methode();
    Ok(InfosDesinstallation {
        commande: commande_manuelle(&methode),
        methode,
        donnees: chemins
            .as_ref()
            .map(|c| c.racine.to_string_lossy().into_owned()),
        configuration: chemins
            .as_ref()
            .map(|c| c.config.to_string_lossy().into_owned()),
        paquet: PAQUET.into(),
    })
}

/// Export des données dans `dossier` par `estran bureau exporter` ; renvoie le chemin.
#[tauri::command]
pub async fn exporter_donnees(
    app: AppHandle,
    webview: tauri::Webview,
    dossier: String,
) -> Result<String, String> {
    fenetres::verifier_origine(&webview)?;
    let exe = coeur::executable(&app)?;
    let chemins = app
        .state::<Coeur>()
        .chemins()
        .ok_or("Le cœur n'est pas encore prêt.")?;
    tauri::async_runtime::spawn_blocking(move || {
        let sortie = coeur::commande(&exe, Some(&chemins.dossier))
            .args(["bureau", "exporter", "--dossier", &dossier])
            .output()
            .map_err(|e| e.to_string())?;
        let texte = String::from_utf8_lossy(&sortie.stdout);
        if !sortie.status.success() {
            return Err(format!(
                "L'export a échoué : {}",
                String::from_utf8_lossy(&sortie.stderr).trim()
            ));
        }
        texte
            .lines()
            .last()
            .map(|l| l.trim().to_string())
            .ok_or_else(|| "Export sans chemin d'archive.".to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Arrête le cœur, lance la désinstallation propre au système, puis quitte l'application.
#[tauri::command]
pub async fn lancer_desinstallation(
    app: AppHandle,
    webview: tauri::Webview,
) -> Result<(), String> {
    fenetres::verifier_origine(&webview)?;
    let methode = methode();
    let methode_bloc = methode.clone();
    let exe = executable_application().ok_or("Emplacement de l'application inconnu.")?;
    let app_bloc = app.clone();
    let resultat = tauri::async_runtime::spawn_blocking(move || {
        coeur::arreter(&app_bloc, false, Duration::from_secs(20));
        match methode_bloc {
            Methode::Windows => {
                let dossier = exe.parent().ok_or("Dossier d'installation inconnu.")?;
                Command::new(dossier.join("uninstall.exe"))
                    .arg("/DONNEES_TRAITEES")
                    .spawn()
                    .map(|_| ())
                    .map_err(|e| format!("Programme de désinstallation introuvable : {e}"))
            }
            Methode::Macos => {
                // …/Estran.app/Contents/MacOS/estran-bureau → …/Estran.app
                let paquet = exe
                    .ancestors()
                    .find(|p| p.extension().map(|e| e == "app").unwrap_or(false))
                    .ok_or("Paquet .app introuvable.")?
                    .to_path_buf();
                let chemin_echappe = paquet
                    .display()
                    .to_string()
                    .replace('\\', "\\\\")
                    .replace('"', "\\\"");
                let script = format!(
                    "tell application \"Finder\" to delete POSIX file \"{chemin_echappe}\""
                );
                Command::new("osascript")
                    .args(["-e", &script])
                    .status()
                    .map_err(|e| e.to_string())
                    .and_then(|s| {
                        if s.success() {
                            Ok(())
                        } else {
                            Err("Le Finder a refusé.".into())
                        }
                    })
            }
            Methode::Deb | Methode::Rpm => {
                let gestionnaire: &[&str] = if methode_bloc == Methode::Deb {
                    &["dpkg", "--remove"]
                } else {
                    &["rpm", "-e"]
                };
                Command::new("pkexec")
                    .args(gestionnaire)
                    .arg(PAQUET)
                    .status()
                    .map_err(|e| format!("pkexec indisponible ({e})"))
                    .and_then(|s| {
                        if s.success() {
                            Ok(())
                        } else {
                            Err("Désinstallation refusée ou annulée.".into())
                        }
                    })
            }
            Methode::Appimage => std::env::var("APPIMAGE")
                .map_err(|e| e.to_string())
                .and_then(|f| std::fs::remove_file(f).map_err(|e| e.to_string())),
            Methode::Inconnue => Err("Mode d'installation inconnu.".into()),
        }
    })
    .await
    .map_err(|e| format!("Échec interne lors de la désinstallation : {e}"))?;
    match resultat {
        Ok(()) => {
            app.exit(0);
            Ok(())
        }
        Err(e) => {
            coeur::reprendre(&app);
            let manuel = commande_manuelle(&methode)
                .map(|c| format!(" Vous pouvez aussi lancer dans un terminal : {c}"))
                .unwrap_or_default();
            Err(format!("{e}.{manuel}"))
        }
    }
}
