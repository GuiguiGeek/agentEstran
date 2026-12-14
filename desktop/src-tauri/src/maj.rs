//! Mises à jour signées (EF-INS-07, ET-PLT-05 ; ADR 0045).
//!
//! 1. Le module de mise à jour de Tauri lit `latest.json` de la dernière version publiée et
//!    vérifie la signature minisign du paquet avec la clé publique embarquée.
//! 2. Avant d'installer : point de sauvegarde par `POST /api/bureau/sauvegarde` (refus si le
//!    cœur ne peut pas le créer), inscrit dans `<dossier>/bureau-maj.json`, puis arrêt propre
//!    du cœur (ses fichiers vont être remplacés).
//! 3. Retour arrière : la version précédente est réinstallée depuis sa propre publication
//!    (`releases/download/v<version>/latest.json`, signature vérifiée de même) ; à son premier
//!    lancement, elle restaure les données du point pris avant la mise à jour
//!    (`estran sauvegarde restaurer <point> --oui --avec-config`) avant de lancer le cœur.

use std::fs;
use std::path::{Path, PathBuf};
use std::time::Duration;

use serde::{Deserialize, Serialize};
use serde_json::json;
use tauri::{AppHandle, Emitter, Manager, Url};
use tauri_plugin_updater::UpdaterExt;

use crate::coeur::{self, Chemins, Coeur, Statut};
use crate::fenetres;

/// Dépôt où sont publiées les versions (surchargeable à la construction).
const DEPOT: &str = match option_env!("DEPOT_MAJ_ESTRAN") {
    Some(depot) => depot,
    None => "https://github.com/GuiguiGeek/agentEstran",
};
const NOM_ETAT: &str = "bureau-maj.json";

#[derive(Clone, Debug, Default, Deserialize, Serialize, PartialEq)]
pub struct Passage {
    pub de: String,
    pub vers: String,
    pub point: String,
    pub le: String,
}

#[derive(Clone, Debug, Default, Deserialize, Serialize, PartialEq)]
pub struct EtatMaj {
    #[serde(default)]
    pub historique: Vec<Passage>,
    #[serde(default)]
    pub retour_en_attente: Option<Passage>,
}

impl EtatMaj {
    pub fn lire(dossier: &Path) -> Self {
        fs::read_to_string(dossier.join(NOM_ETAT))
            .ok()
            .and_then(|t| serde_json::from_str(&t).ok())
            .unwrap_or_default()
    }

    pub fn ecrire(&self, dossier: &Path) -> Result<(), String> {
        let chemin = dossier.join(NOM_ETAT);
        let temporaire = chemin.with_extension("json.tmp");
        let texte = serde_json::to_string_pretty(self).map_err(|e| e.to_string())?;
        fs::write(&temporaire, texte).map_err(|e| e.to_string())?;
        fs::rename(&temporaire, &chemin).map_err(|e| e.to_string())
    }

    /// Le passage qui a mené à la version `actuelle`, s'il est connu : on peut y revenir.
    pub fn retour_possible(&self, actuelle: &str) -> Option<&Passage> {
        self.historique.iter().rev().find(|p| p.vers == actuelle)
    }
}

#[derive(Serialize)]
pub struct InfosMaj {
    version: String,
    configure: bool,
    retour: Option<Passage>,
    depot: String,
}

#[derive(Serialize)]
pub struct Disponible {
    version: String,
    notes: Option<String>,
    date: Option<String>,
}

fn version(app: &AppHandle) -> String {
    app.package_info().version.to_string()
}

fn dossier(app: &AppHandle) -> Result<PathBuf, String> {
    app.state::<Coeur>()
        .chemins()
        .map(|c| c.dossier)
        .ok_or_else(|| "Le cœur n'est pas encore prêt : réessayez dans un instant.".to_string())
}

/// Clé publique embarquée : sans elle (construction sans clé), pas de mise à jour.
fn configure(app: &AppHandle) -> bool {
    app.config()
        .plugins
        .0
        .get("updater")
        .and_then(|u| u.get("pubkey"))
        .and_then(|p| p.as_str())
        .map(|p| !p.trim().is_empty())
        .unwrap_or(false)
}

#[tauri::command]
pub fn infos_maj(app: AppHandle, webview: tauri::Webview) -> Result<InfosMaj, String> {
    fenetres::verifier_origine(&webview)?;
    let actuelle = version(&app);
    let retour = dossier(&app)
        .ok()
        .and_then(|d| EtatMaj::lire(&d).retour_possible(&actuelle).cloned());
    Ok(InfosMaj {
        version: actuelle,
        configure: configure(&app),
        retour,
        depot: DEPOT.into(),
    })
}

#[tauri::command]
pub async fn verifier_maj(
    app: AppHandle,
    webview: tauri::Webview,
) -> Result<Option<Disponible>, String> {
    fenetres::verifier_origine(&webview)?;
    if !configure(&app) {
        return Err(non_configure());
    }
    let maj = app
        .updater()
        .map_err(|e| e.to_string())?
        .check()
        .await
        .map_err(|e| format!("Recherche impossible : {e}"))?;
    Ok(maj.map(|m| Disponible {
        version: m.version.clone(),
        notes: m.body.clone(),
        date: m.date.map(|d| d.to_string()),
    }))
}

fn non_configure() -> String {
    "Cette version a été construite sans clé de signature : les mises à jour automatiques \
     sont désactivées. Installez la nouvelle version à la main."
        .into()
}

/// Point de sauvegarde préalable, créé par le cœur en marche.
fn point_prealable(app: &AppHandle, de: &str, vers: &str) -> Result<String, String> {
    let coeur = app.state::<Coeur>();
    if !matches!(coeur.statut(), Statut::Pret { .. }) {
        return Err(
            "Le cœur doit être démarré pour créer le point de sauvegarde préalable. \
                    La mise à jour n'a pas été installée."
                .into(),
        );
    }
    let (url, jeton) = coeur.acces().ok_or("Adresse du cœur introuvable.")?;
    let reponse: serde_json::Value = coeur::envoyer(&url, &jeton, "api/bureau/sauvegarde")
        .send_json(json!({ "version_actuelle": de, "version_cible": vers }))
        .map_err(|e| {
            format!("Point de sauvegarde non créé ({e}) : la mise à jour n'a pas été installée.")
        })?
        .into_json()
        .map_err(|e| e.to_string())?;
    reponse["etiquette"]
        .as_str()
        .map(str::to_string)
        .ok_or_else(|| "Réponse du cœur sans étiquette de point.".into())
}

fn maintenant() -> String {
    // Secondes depuis l'époque Unix : lisible par l'interface sans dépendance de date.
    let s = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    s.to_string()
}

async fn telecharger_et_installer(
    app: &AppHandle,
    maj: tauri_plugin_updater::Update,
) -> Result<(), String> {
    let emetteur = app.clone();
    let mut recu: u64 = 0;
    let resultat = maj
        .download_and_install(
            move |morceau, total| {
                recu += morceau as u64;
                let _ = emetteur.emit("maj-progression", json!({ "recu": recu, "total": total }));
            },
            || {},
        )
        .await;
    if let Err(e) = resultat {
        coeur::reprendre(app);
        return Err(format!(
            "Installation impossible : {e}. Estran continue avec la version actuelle."
        ));
    }
    app.restart();
}

#[tauri::command]
pub async fn installer_maj(app: AppHandle, webview: tauri::Webview) -> Result<(), String> {
    fenetres::verifier_origine(&webview)?;
    if !configure(&app) {
        return Err(non_configure());
    }
    let maj = app
        .updater()
        .map_err(|e| e.to_string())?
        .check()
        .await
        .map_err(|e| format!("Recherche impossible : {e}"))?
        .ok_or("Aucune mise à jour disponible.")?;
    let de = version(&app);
    let dossier = dossier(&app)?;
    let _ = app.emit("maj-etape", "Création du point de sauvegarde…");
    let app_point = app.clone();
    let de_point = de.clone();
    let vers_point = maj.version.clone();
    let point = tauri::async_runtime::spawn_blocking(move || {
        point_prealable(&app_point, &de_point, &vers_point)
    })
    .await
    .map_err(|e| format!("Échec interne lors de la sauvegarde préalable : {e}"))??;
    let passage = Passage {
        de,
        vers: maj.version.clone(),
        point,
        le: maintenant(),
    };
    let mut etat = EtatMaj::lire(&dossier);
    etat.historique.push(passage.clone());
    etat.ecrire(&dossier)?;
    let _ = app.emit("maj-etape", "Arrêt du cœur…");
    let app_arret = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        coeur::arreter(&app_arret, true, Duration::from_secs(30));
    })
    .await
    .map_err(|e| format!("Échec interne lors de l'arrêt du cœur : {e}"))?;
    let _ = app.emit(
        "maj-etape",
        "Téléchargement et vérification de la signature…",
    );
    let resultat = telecharger_et_installer(&app, maj).await;
    if resultat.is_err() {
        let mut etat = EtatMaj::lire(&dossier);
        if let Some(pos) = etat.historique.iter().rposition(|p| p == &passage) {
            etat.historique.remove(pos);
            let _ = etat.ecrire(&dossier);
        }
    }
    resultat
}

#[tauri::command]
pub async fn revenir_version(app: AppHandle, webview: tauri::Webview) -> Result<(), String> {
    fenetres::verifier_origine(&webview)?;
    if !configure(&app) {
        return Err(non_configure());
    }
    let actuelle = version(&app);
    let dossier = dossier(&app)?;
    let mut etat = EtatMaj::lire(&dossier);
    let passage = etat
        .retour_possible(&actuelle)
        .cloned()
        .ok_or("Aucune version précédente connue sur cette machine.")?;
    let adresse = format!("{DEPOT}/releases/download/v{}/latest.json", passage.de);
    let url = Url::parse(&adresse).map_err(|e| e.to_string())?;
    let precedente = passage.de.clone();
    let maj = app
        .updater_builder()
        .endpoints(vec![url])
        .map_err(|e| e.to_string())?
        .version_comparator(move |_actuelle, distante| distante.version.to_string() == precedente)
        .build()
        .map_err(|e| e.to_string())?
        .check()
        .await
        .map_err(|e| format!("Version {} introuvable : {e}", passage.de))?
        .ok_or_else(|| format!("Version {} introuvable dans les publications.", passage.de))?;
    etat.retour_en_attente = Some(passage);
    etat.ecrire(&dossier)?;
    let _ = app.emit("maj-etape", "Arrêt du cœur…");
    let app_arret = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        coeur::arreter(&app_arret, true, Duration::from_secs(30));
    })
    .await
    .map_err(|e| format!("Échec interne lors de l'arrêt du cœur : {e}"))?;
    let _ = app.emit("maj-etape", "Téléchargement de la version précédente…");
    let resultat = telecharger_et_installer(&app, maj).await;
    if resultat.is_err() {
        let mut etat = EtatMaj::lire(&dossier);
        etat.retour_en_attente = None;
        let _ = etat.ecrire(&dossier);
    }
    resultat
}

/// Au démarrage d'une version réinstallée par un retour arrière : restaure les données du
/// point pris avant la mise à jour, avant que le cœur ne démarre.
pub fn appliquer_retour_en_attente(
    app: &AppHandle,
    exe: &Path,
    chemins: &Chemins,
) -> Result<(), String> {
    let mut etat = EtatMaj::lire(&chemins.dossier);
    let Some(passage) = etat.retour_en_attente.clone() else {
        return Ok(());
    };
    if passage.de != version(app) {
        // Le retour n'a pas eu lieu (installation interrompue) : on oublie la demande.
        etat.retour_en_attente = None;
        return etat.ecrire(&chemins.dossier);
    }
    let sortie = coeur::commande(exe, Some(&chemins.dossier))
        .args([
            "sauvegarde",
            "restaurer",
            &passage.point,
            "--oui",
            "--avec-config",
        ])
        .output()
        .map_err(|e| e.to_string())?;
    if !sortie.status.success() {
        return Err(format!(
            "La version {} est réinstallée, mais la restauration du point {} a échoué : {}",
            passage.de,
            passage.point,
            String::from_utf8_lossy(&sortie.stderr).trim()
        ));
    }
    etat.retour_en_attente = None;
    etat.historique.retain(|p| p != &passage);
    etat.ecrire(&chemins.dossier)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retour_possible_vers_la_version_d_avant() {
        let etat = EtatMaj {
            historique: vec![
                Passage {
                    de: "0.1.0".into(),
                    vers: "0.2.0".into(),
                    point: "p1".into(),
                    le: "1".into(),
                },
                Passage {
                    de: "0.2.0".into(),
                    vers: "0.3.0".into(),
                    point: "p2".into(),
                    le: "2".into(),
                },
            ],
            retour_en_attente: None,
        };
        assert_eq!(
            etat.retour_possible("0.3.0").map(|p| p.point.as_str()),
            Some("p2")
        );
        assert_eq!(
            etat.retour_possible("0.2.0").map(|p| p.de.as_str()),
            Some("0.1.0")
        );
        assert!(etat.retour_possible("0.4.0").is_none());
    }

    #[test]
    fn etat_lu_et_ecrit() {
        let dossier = std::env::temp_dir().join(format!("estran-maj-{}", std::process::id()));
        fs::create_dir_all(&dossier).unwrap();
        assert_eq!(EtatMaj::lire(&dossier), EtatMaj::default());
        let etat = EtatMaj {
            historique: vec![Passage {
                de: "a".into(),
                vers: "b".into(),
                point: "p".into(),
                le: "0".into(),
            }],
            retour_en_attente: None,
        };
        etat.ecrire(&dossier).unwrap();
        assert_eq!(EtatMaj::lire(&dossier), etat);
        fs::remove_dir_all(&dossier).unwrap();
    }
}
