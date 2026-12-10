//! Select one implementation at compile time, retaining the original PyO3
//! candidate as a baseline. Both use the same private cp310-abi3 contract.
#[cfg(not(feature = "raw-kernel"))]
mod pyo3_kernel;
#[cfg(feature = "raw-kernel")]
mod raw;
