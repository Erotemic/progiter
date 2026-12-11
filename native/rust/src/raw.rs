//! Direct stable-ABI kernel, shared by the maintained minimal-runtime crate
//! and the developer FFI controls. The Python engine owns progress policy.
//!
//! Safety boundary: CPython allocates/zeros these repr(C) heap objects,
//! retains their heap types, and calls slots with the GIL held. All object
//! fields are raw pointers or integers; no Rust references to mutable
//! Python-owned state survive a Python call (which may run user code or
//! release the GIL). Stored non-null object pointers own one reference.
//! Never use on free-threaded CPython. No version-specific type internals.
// The historical build re-exported FFI via the high-level PyO3 crate.
// The lean build uses exactly the same pinned declarations directly.
#[cfg(feature = "pyo3-wrapper")]
use pyo3::ffi as f;
#[cfg(not(feature = "pyo3-wrapper"))]
use pyo3_ffi as f;
use core::ffi::{c_char, c_int, c_void};
use core::mem::{size_of, transmute};
use core::ptr::{addr_of_mut, null, null_mut, replace};

type Obj = *mut f::PyObject;

// Use stable, exported reference-management functions rather than inlining
// interpreter-version-dependent reference-count operations.
#[inline]
unsafe fn new_ref(p: Obj) -> Obj {
    f::Py_IncRef(p);
    p
}
#[inline]
unsafe fn replace_ref(slot: *mut Obj, value: Obj) {
    let old = replace(slot, value);
    if !old.is_null() { f::Py_DecRef(old); }
}

// Local owned references. Null denotes a failed C API call, or no reference.
// Release these while still under the GIL. The hot integer path creates none.
struct Owned(Obj);
impl Drop for Owned {
    #[inline]
    fn drop(&mut self) {
        if !self.0.is_null() { unsafe { f::Py_DecRef(self.0) } }
    }
}

#[repr(C)]
struct Number {
    value: i64,
    object: Obj,
    initialized: c_int,
}
#[repr(C)]
struct State {
    head: f::PyObject,
    count: Number,
    deadline: Number,
    finished: Obj,
}
#[repr(C)]
struct Kernel {
    head: f::PyObject,
    state: *mut State,
    source: Obj,
    probe: Obj,
    one: Obj,
    resumed: c_int,
    exhausted: c_int,
    initialized: c_int,
    running: c_int,
}
#[repr(C)]
struct ModuleState {
    state_type: *mut f::PyTypeObject,
    kernel_type: *mut f::PyTypeObject,
}

unsafe fn number_set(n: *mut Number, value: Obj) -> c_int {
    if value.is_null() {
        f::PyErr_SetString(f::PyExc_AttributeError, c"cannot delete kernel state".as_ptr());
        return -1;
    }
    if f::PyLong_CheckExact(value) != 0 {
        let mut overflow = 0;
        let v = f::PyLong_AsLongLongAndOverflow(value, &mut overflow);
        if !f::PyErr_Occurred().is_null() { return -1; }
        if overflow == 0 {
            (*n).value = v;
            (*n).initialized = 1;
            replace_ref(addr_of_mut!((*n).object), null_mut());
            return 0;
        }
    }
    (*n).initialized = 1;
    replace_ref(addr_of_mut!((*n).object), new_ref(value));
    0
}
unsafe fn number_get(n: *mut Number) -> Obj {
    if (*n).initialized == 0 {
        f::PyErr_SetString(f::PyExc_AttributeError, c"uninitialized kernel state".as_ptr());
        null_mut()
    } else if !(*n).object.is_null() {
        new_ref((*n).object)
    } else {
        f::PyLong_FromLongLong((*n).value)
    }
}
unsafe extern "C" fn get_count(o: Obj, _: *mut c_void) -> Obj {
    number_get(addr_of_mut!((*o.cast::<State>()).count))
}
unsafe extern "C" fn get_deadline(o: Obj, _: *mut c_void) -> Obj {
    number_get(addr_of_mut!((*o.cast::<State>()).deadline))
}
unsafe extern "C" fn set_count(o: Obj, v: Obj, _: *mut c_void) -> c_int {
    number_set(addr_of_mut!((*o.cast::<State>()).count), v)
}
unsafe extern "C" fn set_deadline(o: Obj, v: Obj, _: *mut c_void) -> c_int {
    number_set(addr_of_mut!((*o.cast::<State>()).deadline), v)
}
unsafe extern "C" fn get_finished(o: Obj, _: *mut c_void) -> Obj {
    let flag = (*o.cast::<State>()).finished;
    if flag.is_null() {
        f::PyErr_SetString(f::PyExc_AttributeError, c"uninitialized kernel state".as_ptr());
        null_mut()
    } else { new_ref(flag) }
}
unsafe extern "C" fn set_finished(o: Obj, value: Obj, _: *mut c_void) -> c_int {
    if value.is_null() {
        f::PyErr_SetString(f::PyExc_AttributeError, c"cannot delete kernel state".as_ptr());
        return -1;
    }
    replace_ref(addr_of_mut!((*o.cast::<State>()).finished), new_ref(value));
    0
}

// CPython 3.10's keyword-name array uses char**. Its strings are read-only.
unsafe fn parse_three(args: Obj, kwds: Obj, format: *const c_char,
                      mut names: [*mut c_char; 4]) -> Option<[Obj; 3]> {
    let (mut a, mut b, mut c): (Obj, Obj, Obj) = (null_mut(), null_mut(), null_mut());
    if f::PyArg_ParseTupleAndKeywords(args, kwds, format, names.as_mut_ptr(),
                                     &mut a as *mut Obj, &mut b as *mut Obj, &mut c as *mut Obj) == 0 {
        None
    } else { Some([a, b, c]) }
}
unsafe extern "C" fn state_init(o: Obj, args: Obj, kwds: Obj) -> c_int {
    let Some([count, deadline, finished]) = parse_three(args, kwds, c"OOO:State".as_ptr(),
        [c"count".as_ptr().cast_mut(), c"deadline".as_ptr().cast_mut(),
         c"finished".as_ptr().cast_mut(), null_mut()]) else { return -1; };
    if set_count(o, count, null_mut()) < 0 || set_deadline(o, deadline, null_mut()) < 0 {
        return -1;
    }
    set_finished(o, finished, null_mut())
}

// Py_VISIT equivalent. Heap type references are also part of the GC graph.
macro_rules! visit {
    ($v:ident, $arg:ident, $p:expr) => {{
        let p: Obj = $p;
        if !p.is_null() {
            let result = $v(p, $arg);
            if result != 0 { return result; }
        }
    }};
}
unsafe extern "C" fn state_traverse(o: Obj, v: f::visitproc, arg: *mut c_void) -> c_int {
    let s = o.cast::<State>();
    visit!(v, arg, f::Py_TYPE(o).cast());
    visit!(v, arg, (*s).count.object);
    visit!(v, arg, (*s).deadline.object);
    visit!(v, arg, (*s).finished);
    0
}
unsafe extern "C" fn state_clear(o: Obj) -> c_int {
    let s = o.cast::<State>();
    (*s).count.initialized = 0;
    (*s).deadline.initialized = 0;
    replace_ref(addr_of_mut!((*s).count.object), null_mut());
    replace_ref(addr_of_mut!((*s).deadline.object), null_mut());
    replace_ref(addr_of_mut!((*s).finished), null_mut());
    0
}
// Match CPython's heap-type deallocation contract. tp_free is provided by
// PyType_GenericAlloc / the GC heap type, not a version-specific type field.
unsafe fn dealloc(o: Obj, clear: unsafe extern "C" fn(Obj) -> c_int) {
    let ty = f::Py_TYPE(o);
    f::PyObject_GC_UnTrack(o.cast());
    clear(o);
    // A GC heap type always has tp_free. Do not transmute null to a Rust
    // function pointer even if a corrupted type violates that invariant.
    let slot = f::PyType_GetSlot(ty, f::Py_tp_free);
    if slot.is_null() {
        f::Py_FatalError(c"ProgIter native type has no free slot".as_ptr());
    }
    let free: unsafe extern "C" fn(*mut c_void) = transmute(slot);
    free(o.cast());
    f::Py_DecRef(ty.cast());
}
unsafe extern "C" fn state_dealloc(o: Obj) { dealloc(o, state_clear); }

unsafe extern "C" fn kernel_traverse(o: Obj, v: f::visitproc, arg: *mut c_void) -> c_int {
    let k = o.cast::<Kernel>();
    visit!(v, arg, f::Py_TYPE(o).cast());
    visit!(v, arg, (*k).state.cast());
    visit!(v, arg, (*k).source);
    visit!(v, arg, (*k).probe);
    visit!(v, arg, (*k).one);
    0
}
unsafe extern "C" fn kernel_clear(o: Obj) -> c_int {
    let k = o.cast::<Kernel>();
    (*k).exhausted = 1;
    let state = replace(addr_of_mut!((*k).state), null_mut());
    if !state.is_null() { f::Py_DecRef(state.cast()); }
    replace_ref(addr_of_mut!((*k).source), null_mut());
    replace_ref(addr_of_mut!((*k).probe), null_mut());
    replace_ref(addr_of_mut!((*k).one), null_mut());
    0
}
unsafe extern "C" fn kernel_dealloc(o: Obj) { dealloc(o, kernel_clear); }
unsafe extern "C" fn kernel_init(o: Obj, args: Obj, kwds: Obj) -> c_int {
    let Some([state, source, probe]) = parse_three(args, kwds, c"OOO:Kernel".as_ptr(),
        [c"state".as_ptr().cast_mut(), c"source".as_ptr().cast_mut(),
         c"probe".as_ptr().cast_mut(), null_mut()]) else { return -1; };
    let k = o.cast::<Kernel>();
    if (*k).initialized != 0 {
        f::PyErr_SetString(f::PyExc_RuntimeError, c"cannot reinitialize a kernel".as_ptr());
        return -1;
    }
    let m = f::PyType_GetModuleState(f::Py_TYPE(o)).cast::<ModuleState>();
    if m.is_null() { return -1; }
    if f::Py_TYPE(state) != (*m).state_type || f::PyCallable_Check(probe) == 0 {
        f::PyErr_SetString(f::PyExc_TypeError, c"kernel requires native state and callable probe".as_ptr());
        return -1;
    }
    (*k).initialized = 1;
    (*k).state = new_ref(state).cast();
    (*k).source = f::PyObject_GetIter(source);
    if (*k).source.is_null() { return -1; }
    (*k).probe = new_ref(probe);
    (*k).one = f::PyLong_FromLong(1);
    if (*k).one.is_null() { -1 } else { 0 }
}

// Convert a hook's StopIteration into RuntimeError as a generator does.
// Source exhaustion is handled separately by PyIter_Next.
#[cold]
unsafe fn hook_error(k: *mut Kernel) -> Obj {
    (*k).exhausted = 1;
    if f::PyErr_ExceptionMatches(f::PyExc_StopIteration) != 0 {
        let (mut ty, mut value, mut traceback): (Obj, Obj, Obj) = (null_mut(), null_mut(), null_mut());
        f::PyErr_Fetch(&mut ty, &mut value, &mut traceback);
        f::PyErr_NormalizeException(&mut ty, &mut value, &mut traceback);
        let (_ty, value, traceback) = (Owned(ty), Owned(value), Owned(traceback));
        if !value.0.is_null() && !traceback.0.is_null() {
            f::PyException_SetTraceback(value.0, traceback.0);
        }
        let error = Owned(f::PyObject_CallFunction(f::PyExc_RuntimeError,
                                                   c"s".as_ptr(), c"generator raised StopIteration".as_ptr()));
        if !error.0.is_null() {
            if !value.0.is_null() {
                f::PyException_SetCause(error.0, new_ref(value.0));
                f::PyException_SetContext(error.0, new_ref(value.0));
            }
            f::PyErr_SetObject(f::PyExc_RuntimeError, error.0);
        }
    }
    null_mut()
}
#[cold]
unsafe fn compare_objects(s: *mut State) -> c_int {
    let n = Owned(number_get(addr_of_mut!((*s).count)));
    if n.0.is_null() { return -1; }
    let d = Owned(number_get(addr_of_mut!((*s).deadline)));
    if d.0.is_null() { return -1; }
    f::PyObject_RichCompareBool(n.0, d.0, f::Py_GE)
}
#[cold]
unsafe fn increment_object(s: *mut State, one: Obj) -> c_int {
    let n = Owned(number_get(addr_of_mut!((*s).count)));
    if n.0.is_null() { return -1; }
    let v = Owned(f::PyNumber_InPlaceAdd(n.0, one));
    if v.0.is_null() { return -1; }
    number_set(addr_of_mut!((*s).count), v.0)
}

// The main experiment: no PyO3 borrow guards, iterator wrapper, Python
// integer conversions or RAII allocations on the normal integer path.
// Do NOT cache the count across PyIter_Next: source code can correct it.
#[inline]
unsafe fn next_inner(k: *mut Kernel) -> Obj {
    if (*k).exhausted != 0 { return null_mut(); }
    let s = (*k).state;
    if s.is_null() || (*k).source.is_null() || (*k).probe.is_null() || (*k).one.is_null() {
        f::PyErr_SetString(f::PyExc_RuntimeError, c"uninitialized kernel".as_ptr());
        return null_mut();
    }
    if (*k).resumed != 0 {
        if (*s).finished != f::Py_False() {
            let flag = Owned(get_finished(s.cast(), null_mut()));
            if flag.0.is_null() { return hook_error(k); }
            let done = f::PyObject_IsTrue(flag.0);
            drop(flag);
            if done < 0 { return hook_error(k); }
            if done != 0 { (*k).exhausted = 1; return null_mut(); }
        }
        let due = if (*s).count.initialized != 0 && (*s).deadline.initialized != 0
            && (*s).count.object.is_null() && (*s).deadline.object.is_null() {
            ((*s).count.value >= (*s).deadline.value) as c_int
        } else { compare_objects(s) };
        if due < 0 { return hook_error(k); }
        if due != 0 {
            let result = Owned(f::PyObject_CallNoArgs((*k).probe));
            if result.0.is_null() { return hook_error(k); }
        }
    }
    let item = f::PyIter_Next((*k).source);
    if item.is_null() { (*k).exhausted = 1; return null_mut(); }
    // State must be read AFTER invoking the potentially reentrant source.
    let incremented = if (*s).count.initialized != 0 && (*s).count.object.is_null() {
        // checked_add is total, including under overflow-checking profiles.
        match (*s).count.value.checked_add(1) {
            Some(value) => { (*s).count.value = value; true }
            None => false,
        }
    } else { false };
    if !incremented && increment_object(s, (*k).one) < 0 {
        f::Py_DecRef(item);
        return hook_error(k);
    }
    (*k).resumed = 1;
    item
}
unsafe extern "C" fn kernel_next(o: Obj) -> Obj {
    let k = o.cast::<Kernel>();
    if (*k).running != 0 {
        f::PyErr_SetString(f::PyExc_ValueError, c"kernel already executing".as_ptr());
        return null_mut();
    }
    (*k).running = 1;
    let result = next_inner(k);
    (*k).running = 0;
    result
}
unsafe extern "C" fn kernel_send(o: Obj, _: Obj) -> Obj {
    let result = kernel_next(o);
    if result.is_null() && f::PyErr_Occurred().is_null() {
        f::PyErr_SetNone(f::PyExc_StopIteration);
    }
    result
}

// CPython descriptors retain the method/getset table pointers. They must
// therefore have static lifetime. The type spec/slot arrays are copied.
static mut STATE_GETSET: [f::PyGetSetDef; 4] = [
    f::PyGetSetDef { name: c"count".as_ptr(), get: Some(get_count), set: Some(set_count), doc: null(), closure: null_mut() },
    f::PyGetSetDef { name: c"deadline".as_ptr(), get: Some(get_deadline), set: Some(set_deadline), doc: null(), closure: null_mut() },
    f::PyGetSetDef { name: c"finished".as_ptr(), get: Some(get_finished), set: Some(set_finished), doc: null(), closure: null_mut() },
    f::PyGetSetDef { name: null(), get: None, set: None, doc: null(), closure: null_mut() },
];
static mut KERNEL_METHODS: [f::PyMethodDef; 2] = [
    f::PyMethodDef { ml_name: c"send".as_ptr(), ml_meth: f::PyMethodDefPointer { PyCFunction: kernel_send }, ml_flags: f::METH_O, ml_doc: null() },
    f::PyMethodDef::zeroed(),
];
macro_rules! slot {
    ($id:ident, $func:expr) => { f::PyType_Slot { slot: f::$id, pfunc: $func as *mut c_void } };
}
unsafe fn make_state_type(module: Obj) -> Obj {
    let mut slots = [slot!(Py_tp_new, f::PyType_GenericNew), slot!(Py_tp_init, state_init),
        slot!(Py_tp_dealloc, state_dealloc), slot!(Py_tp_traverse, state_traverse),
        slot!(Py_tp_clear, state_clear), slot!(Py_tp_getset, addr_of_mut!(STATE_GETSET)),
        f::PyType_Slot { slot: 0, pfunc: null_mut() }];
    let mut spec = f::PyType_Spec { name: c"progiter._native.State".as_ptr(), basicsize: size_of::<State>() as c_int,
        itemsize: 0, flags: (f::Py_TPFLAGS_DEFAULT | f::Py_TPFLAGS_HAVE_GC) as _, slots: slots.as_mut_ptr() };
    f::PyType_FromModuleAndSpec(module, &mut spec, null_mut())
}
unsafe fn make_kernel_type(module: Obj) -> Obj {
    let mut slots = [slot!(Py_tp_new, f::PyType_GenericNew), slot!(Py_tp_init, kernel_init),
        slot!(Py_tp_dealloc, kernel_dealloc), slot!(Py_tp_traverse, kernel_traverse),
        slot!(Py_tp_clear, kernel_clear), slot!(Py_tp_iter, f::PyObject_SelfIter),
        slot!(Py_tp_iternext, kernel_next), slot!(Py_tp_methods, addr_of_mut!(KERNEL_METHODS)),
        f::PyType_Slot { slot: 0, pfunc: null_mut() }];
    let mut spec = f::PyType_Spec { name: c"progiter._native.Kernel".as_ptr(), basicsize: size_of::<Kernel>() as c_int,
        itemsize: 0, flags: (f::Py_TPFLAGS_DEFAULT | f::Py_TPFLAGS_HAVE_GC) as _, slots: slots.as_mut_ptr() };
    f::PyType_FromModuleAndSpec(module, &mut spec, null_mut())
}
unsafe extern "C" fn module_traverse(module: Obj, v: f::visitproc, arg: *mut c_void) -> c_int {
    let m = f::PyModule_GetState(module).cast::<ModuleState>();
    if !m.is_null() {
        visit!(v, arg, (*m).state_type.cast());
        visit!(v, arg, (*m).kernel_type.cast());
    }
    0
}
unsafe extern "C" fn module_clear(module: Obj) -> c_int {
    let m = f::PyModule_GetState(module).cast::<ModuleState>();
    if !m.is_null() {
        let st = replace(addr_of_mut!((*m).state_type), null_mut());
        let kt = replace(addr_of_mut!((*m).kernel_type), null_mut());
        if !st.is_null() { f::Py_DecRef(st.cast()); }
        if !kt.is_null() { f::Py_DecRef(kt.cast()); }
    }
    0
}
unsafe extern "C" fn module_exec(module: Obj) -> c_int {
    let m = f::PyModule_GetState(module).cast::<ModuleState>();
    if m.is_null() { return -1; }
    // Disallow a second initialization of the same module instance.
    if !(*m).state_type.is_null() || !(*m).kernel_type.is_null() {
        f::PyErr_SetString(f::PyExc_RuntimeError, c"native module already initialized".as_ptr());
        return -1;
    }
    (*m).state_type = make_state_type(module).cast();
    if (*m).state_type.is_null() { return -1; }
    (*m).kernel_type = make_kernel_type(module).cast();
    if (*m).kernel_type.is_null() { return -1; }
    if f::PyModule_AddIntConstant(module, c"KERNEL_ABI".as_ptr(), 1) < 0
        || f::PyModule_AddStringConstant(module, c"IMPLEMENTATION".as_ptr(), crate::IMPLEMENTATION.as_ptr()) < 0
        || f::PyModule_AddStringConstant(module, c"PYTHON_ABI".as_ptr(), c"cp310-abi3".as_ptr()) < 0
        || f::PyModule_AddObjectRef(module, c"State".as_ptr(), (*m).state_type.cast()) < 0
        || f::PyModule_AddObjectRef(module, c"Kernel".as_ptr(), (*m).kernel_type.cast()) < 0 { return -1; }
    0
}
static mut MODULE_SLOTS: [f::PyModuleDef_Slot; 2] = [
    f::PyModuleDef_Slot { slot: f::Py_mod_exec, value: module_exec as *mut c_void },
    f::PyModuleDef_Slot { slot: 0, value: null_mut() },
];
static mut MODULE_DEF: f::PyModuleDef = f::PyModuleDef {
    m_base: f::PyModuleDef_HEAD_INIT,
    m_name: c"_native".as_ptr(), m_doc: c"ProgIter Rust stable-ABI kernel".as_ptr(),
    m_size: size_of::<ModuleState>() as _, m_methods: null_mut(),
    m_slots: addr_of_mut!(MODULE_SLOTS).cast(), m_traverse: Some(module_traverse),
    m_clear: Some(module_clear), m_free: None,
};
#[no_mangle]
pub unsafe extern "C" fn PyInit__native() -> Obj {
    f::PyModuleDef_Init(addr_of_mut!(MODULE_DEF))
}
