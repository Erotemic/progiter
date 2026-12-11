fn main() {
    println!("cargo:rerun-if-changed=../../../native/rust/src/raw.rs");
    // Cargo is used directly, rather than maturin. In particular, macOS
    // needs the extension-module linker options to resolve Python symbols.
    pyo3_build_config::add_extension_module_link_args();
    let config = pyo3_build_config::get();
    assert!(config.abi3, "ProgIter requires stable ABI builds");
    assert_eq!((config.version.major, config.version.minor), (3, 10),
               "ProgIter requires the Python 3.10 ABI floor");
}
