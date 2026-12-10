fn main() {
    // Cargo is used directly, rather than maturin. In particular, macOS
    // needs the extension-module linker options to resolve Python symbols.
    pyo3_build_config::add_extension_module_link_args();
}
