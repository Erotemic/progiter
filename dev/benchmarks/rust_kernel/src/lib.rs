//! Select one implementation at compile time, retaining the original PyO3
//! candidate as a baseline. Both use the same private cp310-abi3 contract.
#[cfg(not(any(feature = "raw-kernel", feature = "pyo3-wrapper")))]
compile_error!("enable raw-kernel or pyo3-wrapper");
#[cfg(all(not(feature = "raw-kernel"), feature = "pyo3-wrapper"))]
mod pyo3_kernel;
#[cfg(feature = "raw-kernel")]
#[path = "../../../../native/rust/src/raw.rs"]
mod raw;

#[cfg(feature = "raw-kernel")]
const IMPLEMENTATION: &core::ffi::CStr = c"rust-ffi";
