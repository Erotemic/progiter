//! A controlled runtime-only experiment using upstream no_std FFI bindings.
//! Build scripts may use std; the target extension need not link it.
#![cfg_attr(feature = "no-std", no_std)]

#[cfg(feature = "pyo3-wrapper")]
compile_error!("use the historical rust_kernel crate for full PyO3");
#[cfg(all(feature = "no-std", not(panic = "abort")))]
compile_error!("the no_std cdylib requires panic=abort (use a compact profile)");
#[cfg(any(not(Py_LIMITED_API), Py_3_11, Py_GIL_DISABLED, PyPy, GraalPy, RustPython))]
compile_error!("this experiment requires conventional CPython cp310-abi3");

#[cfg(feature = "no-std")]
const IMPLEMENTATION: &core::ffi::CStr = c"rust-nostd";
#[cfg(not(feature = "no-std"))]
const IMPLEMENTATION: &core::ffi::CStr = c"rust-ffi-modern";

// A duplicate panic lang item would be a compile error if a target
// dependency linked std. Do not supply fake allocator/personality shims.
// Unexpected Rust panics are fatal; Python exceptions remain ordinary errors.
// The same limitation already applies to panics crossing the raw kernel's
// non-unwinding extern C slots. Do not use this profile to recover a panic.
#[cfg(feature = "no-std")]
#[panic_handler]
fn panic(_info: &core::panic::PanicInfo<'_>) -> ! {
    // All kernel execution occurs on a thread attached to CPython. This
    // stable API terminates the process without unwinding or allocating.
    unsafe { pyo3_ffi::Py_FatalError(c"ProgIter native Rust panic".as_ptr()) }
}

// Exactly the same implementation source as the 0.27 FFI control.
#[path = "../../../../native/rust/src/raw.rs"]
mod raw;

// The upstream FFI crate also declares `alloc` for convenience APIs. The
// kernel uses no Rust heap allocations. Fail closed if a future change uses
// one, rather than adding a second heap allocator to the extension. CPython
// owns and allocates all Python objects as before. This allocator never returns
// a pointer, so there can be no valid deallocation or reallocation of one.
#[cfg(feature = "no-std")]
struct NoRustHeap;
#[cfg(feature = "no-std")]
unsafe impl core::alloc::GlobalAlloc for NoRustHeap {
    unsafe fn alloc(&self, _: core::alloc::Layout) -> *mut u8 {
        pyo3_ffi::Py_FatalError(c"ProgIter unexpectedly requested Rust heap allocation".as_ptr())
    }
    unsafe fn dealloc(&self, _: *mut u8, _: core::alloc::Layout) {
        pyo3_ffi::Py_FatalError(c"ProgIter unexpectedly requested Rust heap deallocation".as_ptr())
    }
}
#[cfg(feature = "no-std")]
#[global_allocator]
static RUST_HEAP: NoRustHeap = NoRustHeap;
