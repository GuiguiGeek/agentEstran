//! Le cœur Python comme processus compagnon (ET-PLT-02, ADR 0044).
//!
//! - `estran-coeur bureau preparer` crée la configuration par défaut et donne les chemins ;
//! - si un cœur répond déjà (lancé en service par `estran demarrage installer`), l'application
//!   s'y rattache sans en lancer un second ;
//! - sinon elle lance `estran-coeur superviseur`, surveille sa santé par
//!   `GET /api/bureau/resume` et le relance après un crash, avec un délai qui double ;
//! - après `PLANTAGES_MAX` plantages en `FENETRE_PLANTAGES`, elle s'arrête de relancer et
//!   affiche un état d'erreur clair avec le journal.

use std::fs::{self, File, OpenOptions};
use std::io::Write as _;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Manager};

use crate::{barre, fenetres, journal, maj};

const INTERVALLE: Duration = Duration::from_secs(2);
const DELAI_DEMARRAGE: Duration = Duration::from_secs(120);
const DELAI_INJOIGNABLE: Duration = Duration::from_secs(15);
const DELAI_FIGE: Duration = Duration::from_secs(120);
const PLANTAGES_MAX: usize = 5;
const FENETRE_PLANTAGES: Duration = Duration::from_secs(600);
const JOURNAL_MAX: u64 = 5_000_000;
/// Exécutable du cœur à utiliser en développement. Le nom ne commence pas par `ESTRAN_` :
/// ces variables surchargent la configuration du cœur.
const VARIABLE_COEUR: &str = "CHEMIN_COEUR_ESTRAN";
/// Posée sur le cœur que l'application lance : il sait qu'elle le relancera (ADR 0077).
const VARIABLE_BUREAU: &str = "BUREAU_ESTRAN";
/// Code de sortie du cœur qui demande une relance après `bureau preparer` : un déplacement
/// des données attend (ADR 0077). Ce n'est pas un plantage.
pub const CODE_REDEMARRAGE: i32 = 75;

/// Chemins de l'installation, donnés par `estran bureau preparer`.
#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Chemins {
    pub version: String,
    pub dossier: PathBuf,
    pub config: PathBuf,
    pub racine: PathBuf,
    pub interface: PathBuf,
    pub jeton: PathBuf,
    pub journal: PathBuf,
}

#[derive(Clone, Debug, Default, PartialEq, Deserialize, Serialize)]
pub struct Agent {
    pub nom: String,
    pub etat: String,
}

/// Réponse de `GET /api/bureau/resume`.
#[derive(Clone, Debug, Default, PartialEq, Deserialize, Serialize)]
pub struct Resume {
    pub version: String,
    pub agents: Vec<Agent>,
    pub approbations_en_attente: u32,
    pub alertes_ouvertes: u32,
}

/// État affiché par la page de chargement et l'icône de la barre système.
#[derive(Clone, Debug, PartialEq, Serialize)]
#[serde(tag = "etat", rename_all = "snake_case")]
pub enum Statut {
    Demarrage {
        message: String,
    },
    Pret {
        url: String,
        externe: bool,
    },
    Injoignable {
        depuis_s: u64,
    },
    Redemarrage {
        tentative: u32,
        dans_s: u64,
        raison: String,
    },
    Erreur {
        message: String,
    },
    Arret,
}

#[derive(Default)]
struct Interne {
    chemins: Option<Chemins>,
    enfant: Option<Child>,
    externe: bool,
    statut: Option<Statut>,
    resume: Option<Resume>,
    plantages: Vec<Instant>,
    relance_demandee: bool,
    arret_demande: bool,
    suspendu: bool,
}

/// État partagé du cœur, géré par Tauri.
#[derive(Default)]
pub struct Coeur {
    interne: Mutex<Interne>,
}

#[derive(Clone, Serialize)]
pub struct Instantane {
    pub statut: Statut,
    pub resume: Option<Resume>,
    pub journal: Option<String>,
    pub version_application: String,
}

impl Coeur {
    pub fn chemins(&self) -> Option<Chemins> {
        self.interne.lock().unwrap().chemins.clone()
    }

    pub fn statut(&self) -> Statut {
        self.interne
            .lock()
            .unwrap()
            .statut
            .clone()
            .unwrap_or(Statut::Demarrage {
                message: "Préparation…".into(),
            })
    }

    pub fn resume(&self) -> Option<Resume> {
        self.interne.lock().unwrap().resume.clone()
    }

    /// Adresse et jeton du cœur qui répond, s'il y en a un.
    pub fn acces(&self) -> Option<(String, String)> {
        let chemins = self.chemins()?;
        lire_acces(&chemins)
    }
}

// --- Commandes des pages locales -------------------------------------------------------------

#[tauri::command]
pub fn statut_coeur(app: AppHandle, webview: tauri::Webview) -> Result<Instantane, String> {
    fenetres::verifier_origine(&webview)?;
    Ok(instantane(&app))
}

#[tauri::command]
pub fn relancer_coeur(app: AppHandle, webview: tauri::Webview) -> Result<(), String> {
    fenetres::verifier_origine(&webview)?;
    relancer(&app);
    Ok(())
}

#[tauri::command]
pub fn ouvrir_journal(app: AppHandle, webview: tauri::Webview) -> Result<(), String> {
    fenetres::verifier_origine(&webview)?;
    let chemins = app.state::<Coeur>().chemins().ok_or("Chemins inconnus.")?;
    let journal = if chemins.journal.is_file() {
        chemins.journal
    } else {
        journal_bureau(&chemins)
    };
    tauri_plugin_opener::open_path(&journal, None::<&str>).map_err(|e| e.to_string())
}

pub fn instantane(app: &AppHandle) -> Instantane {
    let coeur = app.state::<Coeur>();
    Instantane {
        statut: coeur.statut(),
        resume: coeur.resume(),
        journal: coeur
            .chemins()
            .map(|c| c.journal.to_string_lossy().into_owned()),
        version_application: app.package_info().version.to_string(),
    }
}

/// Relance demandée par la personne : remet le compteur de plantages à zéro.
pub fn relancer(app: &AppHandle) {
    let coeur = app.state::<Coeur>();
    let mut interne = coeur.interne.lock().unwrap();
    interne.plantages.clear();
    interne.relance_demandee = true;
    interne.suspendu = false;
    if let Some(enfant) = interne.enfant.as_mut() {
        let _ = enfant.kill();
    }
}

// --- Exécutable et chemins -------------------------------------------------------------------

pub fn executable(app: &AppHandle) -> Result<PathBuf, String> {
    if let Ok(chemin) = std::env::var(VARIABLE_COEUR) {
        return Ok(PathBuf::from(chemin));
    }
    let nom = if cfg!(windows) {
        "estran-coeur.exe"
    } else {
        "estran-coeur"
    };
    let chemin = app
        .path()
        .resource_dir()
        .map_err(|e| e.to_string())?
        .join("coeur")
        .join(nom);
    if chemin.is_file() {
        Ok(chemin)
    } else {
        Err(format!("Cœur d'Estran introuvable : {}", chemin.display()))
    }
}

/// Commande sans fenêtre de console (Windows) et sans entrée standard.
pub fn commande(exe: &Path, dossier: Option<&Path>) -> Command {
    let mut c = Command::new(exe);
    if let Some(dossier) = dossier {
        c.current_dir(dossier);
    }
    c.stdin(Stdio::null()).env_remove(VARIABLE_COEUR);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        c.creation_flags(CREATE_NO_WINDOW);
    }
    c
}

fn preparer(exe: &Path) -> Result<Chemins, String> {
    let sortie = commande(exe, None)
        .args(["bureau", "preparer"])
        .output()
        .map_err(|e| format!("Lancement du cœur impossible : {e}"))?;
    if !sortie.status.success() {
        return Err(format!(
            "Le cœur n'a pas pu préparer la configuration : {}",
            String::from_utf8_lossy(&sortie.stderr).trim()
        ));
    }
    serde_json::from_slice(&sortie.stdout).map_err(|e| format!("Réponse du cœur illisible : {e}"))
}

/// Sortie brute du cœur lancé par l'application (ce qui précède sa journalisation, piles de
/// plantage) : `<données>/journaux/coeur-sortie.log`, lisible dans la page « Débogage ».
fn journal_bureau(chemins: &Chemins) -> PathBuf {
    let dossier = chemins.racine.join("journaux");
    let _ = fs::create_dir_all(&dossier);
    dossier.join("coeur-sortie.log")
}

/// Une ligne de `bureau.log` par changement d'état du cœur.
fn journaliser_statut(statut: &Statut) {
    match statut {
        Statut::Demarrage { message } => journal::info(&format!("Cœur : {message}")),
        Statut::Pret { url, externe } => journal::info(&format!(
            "Cœur prêt sur {url}{}",
            if *externe { " (lancé en service)" } else { "" }
        )),
        Statut::Injoignable { depuis_s } => {
            journal::avertir(&format!("Cœur injoignable depuis {depuis_s} s"))
        }
        Statut::Redemarrage {
            tentative,
            dans_s,
            raison,
        } => journal::avertir(&format!(
            "Cœur arrêté ({raison}) : relance n° {tentative} dans {dans_s} s"
        )),
        Statut::Erreur { message } => journal::erreur(&format!("Cœur en erreur : {message}")),
        Statut::Arret => journal::info("Arrêt du cœur demandé"),
    }
}

pub fn lire_acces(chemins: &Chemins) -> Option<(String, String)> {
    #[derive(Deserialize)]
    struct Adresse {
        url: String,
    }
    let adresse: Adresse =
        serde_json::from_str(&fs::read_to_string(&chemins.interface).ok()?).ok()?;
    let jeton = fs::read_to_string(&chemins.jeton).ok()?.trim().to_string();
    let url = if adresse.url.ends_with('/') {
        adresse.url
    } else {
        format!("{}/", adresse.url)
    };
    Some((url, jeton))
}

pub fn demander(url: &str, jeton: &str, chemin: &str) -> ureq::Request {
    ureq::get(&format!("{url}{chemin}"))
        .set("X-Estran-Bureau", jeton)
        .timeout(Duration::from_secs(5))
}

pub fn envoyer(url: &str, jeton: &str, chemin: &str) -> ureq::Request {
    ureq::post(&format!("{url}{chemin}"))
        .set("X-Estran-Bureau", jeton)
        .set("X-Estran", "1")
        .timeout(Duration::from_secs(120))
}

fn lire_resume(chemins: &Chemins) -> Result<(String, Resume), String> {
    let (url, jeton) = lire_acces(chemins).ok_or("adresse absente")?;
    let resume = demander(&url, &jeton, "api/bureau/resume")
        .call()
        .map_err(|e| e.to_string())?
        .into_json::<Resume>()
        .map_err(|e| e.to_string())?;
    Ok((url, resume))
}

fn lancer(exe: &Path, chemins: &Chemins) -> Result<Child, String> {
    let journal = journal_bureau(chemins);
    if fs::metadata(&journal)
        .map(|m| m.len() > JOURNAL_MAX)
        .unwrap_or(false)
    {
        let _ = fs::rename(&journal, journal.with_extension("log.1"));
    }
    let mut fichier: File = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&journal)
        .map_err(|e| format!("Journal {} : {e}", journal.display()))?;
    let _ = writeln!(
        fichier,
        "--- Lancement du cœur par l'application de bureau ---"
    );
    let erreurs = fichier.try_clone().map_err(|e| e.to_string())?;
    // Adresse d'un cœur précédent qui ne répond plus : on la retire pour ne pas la suivre.
    let _ = fs::remove_file(&chemins.interface);
    let enfant = commande(exe, Some(&chemins.dossier))
        .arg("superviseur")
        .env(VARIABLE_BUREAU, "1")
        .stdout(fichier)
        .stderr(erreurs)
        .spawn()
        .map_err(|e| format!("lancement impossible : {e}"))?;
    journal::info(&format!("Cœur lancé (PID {})", enfant.id()));
    Ok(enfant)
}

// --- Arrêt -----------------------------------------------------------------------------------

/// Arrêt propre (par l'API), puis forcé après `attente`. Un cœur lancé en service n'est
/// arrêté que si `meme_externe` (avant une mise à jour qui remplace ses fichiers).
pub fn arreter(app: &AppHandle, meme_externe: bool, attente: Duration) {
    let coeur = app.state::<Coeur>();
    let (enfant, externe, acces) = {
        let mut interne = coeur.interne.lock().unwrap();
        interne.arret_demande = true;
        interne.statut = Some(Statut::Arret);
        let acces = interne.chemins.as_ref().and_then(lire_acces);
        (interne.enfant.take(), interne.externe, acces)
    };
    if enfant.is_none() && !(externe && meme_externe) {
        return;
    }
    if let Some((url, jeton)) = acces {
        let _ = envoyer(&url, &jeton, "api/bureau/arreter")
            .timeout(Duration::from_secs(5))
            .call();
    }
    if let Some(mut enfant) = enfant {
        let debut = Instant::now();
        while debut.elapsed() < attente {
            if let Ok(Some(_)) = enfant.try_wait() {
                return;
            }
            thread::sleep(Duration::from_millis(200));
        }
        let _ = enfant.kill();
        let _ = enfant.wait();
    }
}

/// Reprend la surveillance après un arrêt pour une opération (mise à jour annulée…).
pub fn reprendre(app: &AppHandle) {
    let coeur = app.state::<Coeur>();
    let mut interne = coeur.interne.lock().unwrap();
    interne.arret_demande = false;
    interne.relance_demandee = true;
}

// --- Boucle de surveillance ------------------------------------------------------------------

fn changer_statut(app: &AppHandle, statut: Statut) -> bool {
    let coeur = app.state::<Coeur>();
    let change = {
        let mut interne = coeur.interne.lock().unwrap();
        let change = interne.statut.as_ref() != Some(&statut);
        interne.statut = Some(statut.clone());
        change
    };
    if change {
        journaliser_statut(&statut);
        let _ = app.emit("statut-coeur", instantane(app));
        fenetres::suivre_statut(app, &statut);
        barre::mettre_a_jour(app);
    }
    change
}

fn attendre(duree: Duration) {
    thread::sleep(duree);
}

pub fn demarrer(app: AppHandle) {
    thread::spawn(move || surveiller(app));
}

fn surveiller(app: AppHandle) {
    let coeur = app.state::<Coeur>();
    let exe = loop {
        match executable(&app) {
            Ok(exe) => break exe,
            Err(message) => {
                changer_statut(&app, Statut::Erreur { message });
                attendre_relance(&app);
            }
        }
    };
    let mut chemins = loop {
        changer_statut(
            &app,
            Statut::Demarrage {
                message: "Préparation de la configuration…".into(),
            },
        );
        match preparer(&exe) {
            Ok(chemins) => break chemins,
            Err(message) => {
                changer_statut(&app, Statut::Erreur { message });
                attendre_relance(&app);
            }
        }
    };
    coeur.interne.lock().unwrap().chemins = Some(chemins.clone());
    journal::definir_dossier(chemins.racine.join("journaux"));

    // Retour à la version précédente : restaurer les données avant de relancer (EF-INS-07).
    loop {
        match maj::appliquer_retour_en_attente(&app, &exe, &chemins) {
            Ok(()) => break,
            Err(message) => {
                changer_statut(&app, Statut::Erreur { message });
                attendre_relance(&app);
                if coeur.interne.lock().unwrap().arret_demande {
                    return;
                }
                continue;
            }
        }
    }

    let mut lance_le: Option<Instant> = None;
    let mut dernier_ok: Option<Instant> = None;
    let mut dernier_resume: Option<Resume> = None;
    let mut prochain_lancement = Instant::now();
    let mut approbations_vues = 0u32;

    loop {
        {
            let mut interne = coeur.interne.lock().unwrap();
            if interne.arret_demande {
                drop(interne);
                attendre(INTERVALLE);
                continue;
            }
            if interne.relance_demandee {
                interne.relance_demandee = false;
                prochain_lancement = Instant::now();
            }
            if interne.suspendu {
                drop(interne);
                attendre(INTERVALLE);
                continue;
            }
        }

        // 1. Le processus que nous avons lancé s'est-il arrêté ?
        let fin = {
            let mut interne = coeur.interne.lock().unwrap();
            match interne.enfant.as_mut().map(|e| e.try_wait()) {
                Some(Ok(Some(code))) => {
                    interne.enfant = None;
                    Some(match code.code() {
                        Some(n) => (format!("code de sortie {n}"), n == CODE_REDEMARRAGE),
                        None => ("arrêt forcé par le système".to_string(), false),
                    })
                }
                Some(Err(e)) => {
                    interne.enfant = None;
                    Some((format!("état du cœur illisible : {e}"), false))
                }
                _ => None,
            }
        };
        if let Some((raison, redemarrer)) = fin {
            if coeur.interne.lock().unwrap().arret_demande {
                continue;
            }
            if redemarrer {
                // Déplacement des données demandé : `bureau preparer` le fait, cœur arrêté,
                // puis donne les nouveaux chemins. Pas un plantage : relance immédiate.
                journal::info("Cœur arrêté pour déplacer les données");
                changer_statut(
                    &app,
                    Statut::Demarrage {
                        message: "Déplacement des données… (cela peut prendre quelques minutes)"
                            .into(),
                    },
                );
                journal::suspendre();
                match preparer(&exe) {
                    Ok(nouveaux) => {
                        chemins = nouveaux;
                        coeur.interne.lock().unwrap().chemins = Some(chemins.clone());
                        prochain_lancement = Instant::now();
                    }
                    Err(message) => programmer_relance(&app, &mut prochain_lancement, message),
                }
                journal::definir_dossier(chemins.racine.join("journaux"));
                lance_le = None;
                dernier_ok = None;
                continue;
            }
            programmer_relance(&app, &mut prochain_lancement, raison);
            lance_le = None;
            dernier_ok = None;
            continue;
        }

        // 2. Santé : le résumé répond-il ?
        match lire_resume(&chemins) {
            Ok((url, resume)) => {
                dernier_ok = Some(Instant::now());
                let externe = {
                    let mut interne = coeur.interne.lock().unwrap();
                    if interne.enfant.is_none() {
                        interne.externe = true;
                    }
                    interne.resume = Some(resume.clone());
                    interne.externe
                };
                if resume.approbations_en_attente > approbations_vues {
                    barre::notifier_approbations(&app, resume.approbations_en_attente);
                }
                approbations_vues = resume.approbations_en_attente;
                let resume_change = dernier_resume.as_ref() != Some(&resume);
                dernier_resume = Some(resume);
                let statut_change = changer_statut(&app, Statut::Pret { url, externe });
                if resume_change && !statut_change {
                    barre::mettre_a_jour(&app);
                    let _ = app.emit("statut-coeur", instantane(&app));
                }
            }
            Err(_) => {
                let (a_un_enfant, externe) = {
                    let interne = coeur.interne.lock().unwrap();
                    (interne.enfant.is_some(), interne.externe)
                };
                if externe {
                    // Le cœur lancé en service ne répond plus : on lance le nôtre.
                    coeur.interne.lock().unwrap().externe = false;
                }
                if !a_un_enfant {
                    if Instant::now() >= prochain_lancement {
                        changer_statut(
                            &app,
                            Statut::Demarrage {
                                message: "Démarrage du cœur…".into(),
                            },
                        );
                        match lancer(&exe, &chemins) {
                            Ok(enfant) => {
                                coeur.interne.lock().unwrap().enfant = Some(enfant);
                                lance_le = Some(Instant::now());
                            }
                            Err(raison) => {
                                programmer_relance(&app, &mut prochain_lancement, raison)
                            }
                        }
                    }
                } else {
                    let depuis_lancement = lance_le.map(|t| t.elapsed()).unwrap_or_default();
                    match dernier_ok {
                        None if depuis_lancement > DELAI_DEMARRAGE => {
                            tuer(&app);
                            programmer_relance(
                                &app,
                                &mut prochain_lancement,
                                "il n'a pas répondu après son démarrage".into(),
                            );
                        }
                        Some(t) if t.elapsed() > DELAI_FIGE => {
                            tuer(&app);
                            programmer_relance(
                                &app,
                                &mut prochain_lancement,
                                "il ne répondait plus".into(),
                            );
                            dernier_ok = None;
                        }
                        Some(t) if t.elapsed() > DELAI_INJOIGNABLE => {
                            changer_statut(
                                &app,
                                Statut::Injoignable {
                                    depuis_s: t.elapsed().as_secs(),
                                },
                            );
                        }
                        _ => {}
                    }
                }
            }
        }
        attendre(INTERVALLE);
    }
}

fn tuer(app: &AppHandle) {
    let coeur = app.state::<Coeur>();
    let enfant = coeur.interne.lock().unwrap().enfant.take();
    if let Some(mut enfant) = enfant {
        let _ = enfant.kill();
        let _ = enfant.wait();
    }
}

/// Délai qui double (2, 4, 8… 60 s) ; arrêt des relances après trop de plantages.
fn programmer_relance(app: &AppHandle, prochain: &mut Instant, raison: String) {
    let coeur = app.state::<Coeur>();
    let tentative = {
        let mut interne = coeur.interne.lock().unwrap();
        interne
            .plantages
            .retain(|t| t.elapsed() < FENETRE_PLANTAGES);
        interne.plantages.push(Instant::now());
        interne.plantages.len()
    };
    if tentative > PLANTAGES_MAX {
        coeur.interne.lock().unwrap().suspendu = true;
        changer_statut(
            app,
            Statut::Erreur {
                message: format!(
                    "Le cœur d'Estran s'est arrêté {tentative} fois en 10 minutes (dernière cause : {raison}). \
                     Les relances automatiques sont suspendues : consultez le journal, puis relancez."
                ),
            },
        );
        return;
    }
    let delai = Duration::from_secs((1u64 << tentative.min(6)).min(60));
    *prochain = Instant::now() + delai;
    changer_statut(
        app,
        Statut::Redemarrage {
            tentative: tentative as u32,
            dans_s: delai.as_secs(),
            raison,
        },
    );
}

fn attendre_relance(app: &AppHandle) {
    let coeur = app.state::<Coeur>();
    loop {
        attendre(INTERVALLE);
        let mut interne = coeur.interne.lock().unwrap();
        if interne.relance_demandee {
            interne.relance_demandee = false;
            return;
        }
    }
}
