fn main() {
    use pyo3_build_config::{PythonAbiKind, PythonImplementation, StableAbi};
    pyo3_build_config::add_extension_module_link_args();
    pyo3_build_config::use_pyo3_cfgs();
    let abi = pyo3_build_config::get().target_abi();
    let version = abi.version();
    assert!(matches!(abi.implementation(), PythonImplementation::CPython));
    assert!(matches!(abi.kind(), PythonAbiKind::Stable(StableAbi::Abi3)));
    assert_eq!((version.major, version.minor), (3, 10), "require cp310-abi3");
    println!("cargo:rerun-if-changed=../../../native/rust/src/raw.rs");
}
