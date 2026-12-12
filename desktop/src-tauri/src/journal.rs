//! Journal de l'application de bureau (ADR 0054) : `<données>/journaux/bureau.log`.
//!
//! Même format texte que les journaux du cœur, pour que la page « Débogage » de l'interface
//! (onglet Fichiers) les montre côte à côte : changements d'état du cœur, lancements,
//! plantages, erreurs de mise à jour et paniques de l'application. Avant que le dossier des
//! données soit connu (préparation du cœur), les lignes attendent en mémoire.

use std::fs::{self, OpenOptions};
use std::io::Write as _;
use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

const TAILLE_MAX: u64 = 5_000_000;
const ATTENTE_MAX: usize = 500;

#[derive(Default)]
struct Etat {
    fichier: Option<PathBuf>,
    en_attente: Vec<String>,
}

static ETAT: Mutex<Etat> = Mutex::new(Etat {
    fichier: None,
    en_attente: Vec::new(),
});

/// `AAAA-MM-JJ HH:MM:SS,mmm` en UTC, sans dépendance de date.
fn horodatage() -> String {
    let duree = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default();
    let secondes = duree.as_secs() as i64;
    let (jours, reste) = (secondes.div_euclid(86_400), secondes.rem_euclid(86_400));
    // Algorithme des jours civils (H. Hinnant).
    let z = jours + 719_468;
    let ere = z.div_euclid(146_097);
    let jde = z.rem_euclid(146_097);
    let ade = (jde - jde / 1460 + jde / 36_524 - jde / 146_096) / 365;
    let jda = jde - (365 * ade + ade / 4 - ade / 100);
    let mp = (5 * jda + 2) / 153;
    let jour = jda - (153 * mp + 2) / 5 + 1;
    let mois = if mp < 10 { mp + 3 } else { mp - 9 };
    let annee = ade + ere * 400 + i64::from(mois <= 2);
    format!(
        "{annee:04}-{mois:02}-{jour:02} {:02}:{:02}:{:02},{:03}",
        reste / 3600,
        (reste % 3600) / 60,
        reste % 60,
        duree.subsec_millis()
    )
}

fn ajouter(fichier: &PathBuf, lignes: &[String]) {
    if fs::metadata(fichier)
        .map(|m| m.len() > TAILLE_MAX)
        .unwrap_or(false)
    {
        let _ = fs::rename(fichier, fichier.with_extension("log.1"));
    }
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(fichier) {
        for ligne in lignes {
            let _ = writeln!(f, "{ligne}");
        }
    }
}

/// Dossier `journaux/` connu : écrit les lignes en attente puis écrit directement.
pub fn definir_dossier(dossier: PathBuf) {
    let _ = fs::create_dir_all(&dossier);
    let fichier = dossier.join("bureau.log");
    let mut etat = ETAT.lock().unwrap_or_else(|e| e.into_inner());
    let attente = std::mem::take(&mut etat.en_attente);
    ajouter(&fichier, &attente);
    etat.fichier = Some(fichier);
}

/// Retour à la mise en attente des lignes (déplacement des données en cours, ADR 0078) :
/// plus aucune écriture dans l'ancien dossier jusqu'au prochain `definir_dossier`.
pub fn suspendre() {
    let mut etat = ETAT.lock().unwrap_or_else(|e| e.into_inner());
    etat.fichier = None;
}

/// Écrit une ligne au niveau donné (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`).
pub fn ecrire(niveau: &str, message: &str) {
    let ligne = format!(
        "{} {niveau} [bureau] estran.bureau : {}",
        horodatage(),
        message.replace('\n', "\n    ")
    );
    if cfg!(debug_assertions) {
        eprintln!("{ligne}");
    }
    let mut etat = ETAT.lock().unwrap_or_else(|e| e.into_inner());
    match etat.fichier.clone() {
        Some(fichier) => ajouter(&fichier, &[ligne]),
        None if etat.en_attente.len() < ATTENTE_MAX => etat.en_attente.push(ligne),
        None => {}
    }
}

pub fn info(message: &str) {
    ecrire("INFO", message);
}

pub fn avertir(message: &str) {
    ecrire("WARNING", message);
}

pub fn erreur(message: &str) {
    ecrire("ERROR", message);
}

/// Les paniques de l'application finissent au journal (niveau CRITICAL) avant l'abandon.
pub fn installer_crochet_panique() {
    let precedent = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        ecrire("CRITICAL", &format!("Panique de l'application : {info}"));
        precedent(info);
    }));
}

#[cfg(test)]
mod tests {
    use super::horodatage;

    #[test]
    fn horodatage_bien_forme() {
        let h = horodatage();
        assert_eq!(h.len(), 23, "{h}");
        assert_eq!(&h[4..5], "-");
        assert_eq!(&h[10..11], " ");
        assert_eq!(&h[19..20], ",");
    }
}
