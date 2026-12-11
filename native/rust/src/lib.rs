//! ProgIter's optional CPython 3.10 stable-ABI accelerator.
//! No Rust standard library, heap allocation, or unwinding across Python slots.
#![no_std]

#[cfg(feature = "pyo3-wrapper")]
compile_error!("the maintained native crate uses low-level FFI only");
#[cfg(not(panic = "abort"))]
compile_error!("the minimal runtime requires panic=abort");
#[cfg(any(not(Py_LIMITED_API), Py_3_11, Py_GIL_DISABLED, PyPy, GraalPy, RustPython))]
compile_error!("ProgIter requires conventional CPython cp310-abi3");

const IMPLEMENTATION: &core::ffi::CStr = c"rust-nostd";

// CPython exceptions must be returned through the C API, not Rust panics.
// A panic indicates an internal invariant violation. Unwinding through C
// slots is invalid; deliberately fail closed instead of risking corruption.
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    unsafe { pyo3_ffi::Py_FatalError(c"ProgIter native Rust panic".as_ptr()) }
}

// Some upstream FFI convenience APIs declare alloc. The kernel must never
// use a Rust allocator. This tripwire is not an allocator for Python objects.
struct NoRustHeap;
unsafe impl core::alloc::GlobalAlloc for NoRustHeap {
    unsafe fn alloc(&self, _: core::alloc::Layout) -> *mut u8 {
        pyo3_ffi::Py_FatalError(c"ProgIter unexpectedly requested Rust heap allocation".as_ptr())
    }
    unsafe fn dealloc(&self, _: *mut u8, _: core::alloc::Layout) {
        pyo3_ffi::Py_FatalError(c"ProgIter unexpectedly requested Rust heap deallocation".as_ptr())
    }
}
#[global_allocator]
static RUST_HEAP: NoRustHeap = NoRustHeap;

mod raw;
