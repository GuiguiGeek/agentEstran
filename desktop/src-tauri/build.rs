fn main() {
    // Dépôt des publications, lu à la compilation par option_env! (src/maj.rs).
    println!("cargo:rerun-if-env-changed=DEPOT_MAJ_ESTRAN");
    tauri_build::build()
}
