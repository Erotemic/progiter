//! Experimental PyO3 implementation of the private iteration-kernel ABI.
//! Not a production dependency. Measure the safe PyO3 path before trying
//! lower-level CPython FFI. The Python engine still owns all progress policy.
use pyo3::exceptions::{PyAttributeError, PyRuntimeError, PyStopIteration, PyTypeError, PyValueError};
use pyo3::gc::PyVisit;
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyInt, PyIterator};
use pyo3::{ffi, PyTraverseError};

// Preserve Python integers outside i64, as well as user-assigned Python objects.
// Only exact builtin integers enter the native fast path.
enum Number {
    Small(i64),
    Object(Py<PyAny>),
    Empty,
}

impl Number {
    fn from_object(value: Bound<'_, PyAny>) -> Self {
        if value.is_exact_instance_of::<PyInt>() {
            if let Ok(n) = value.extract::<i64>() {
                return Self::Small(n);
            }
        }
        Self::Object(value.unbind())
    }

    fn object(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        match self {
            Self::Small(n) => Ok((*n).into_pyobject(py)?.into_any().unbind()),
            Self::Object(obj) => Ok(obj.clone_ref(py)),
            Self::Empty => Err(PyAttributeError::new_err("uninitialized kernel state")),
        }
    }

    fn traverse(&self, visit: &PyVisit<'_>) -> Result<(), PyTraverseError> {
        if let Self::Object(obj) = self {
            visit.call(obj)?;
        }
        Ok(())
    }
}

#[pyclass(module = "progiter._native")]
struct State {
    count: Number,
    deadline: Number,
    finished: Option<Py<PyAny>>,
}

#[pymethods]
impl State {
    #[new]
    fn new(count: Bound<'_, PyAny>, deadline: Bound<'_, PyAny>, finished: Py<PyAny>) -> Self {
        Self { count: Number::from_object(count), deadline: Number::from_object(deadline), finished: Some(finished) }
    }
    #[getter]
    fn count(&self, py: Python<'_>) -> PyResult<Py<PyAny>> { self.count.object(py) }
    #[setter]
    fn set_count(&mut self, value: Bound<'_, PyAny>) { self.count = Number::from_object(value); }
    #[getter]
    fn deadline(&self, py: Python<'_>) -> PyResult<Py<PyAny>> { self.deadline.object(py) }
    #[setter]
    fn set_deadline(&mut self, value: Bound<'_, PyAny>) { self.deadline = Number::from_object(value); }
    #[getter]
    fn finished(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        self.finished.as_ref().map(|v| v.clone_ref(py)).ok_or_else(|| PyAttributeError::new_err("uninitialized kernel state"))
    }
    #[setter]
    fn set_finished(&mut self, value: Py<PyAny>) { self.finished = Some(value); }
    fn __traverse__(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        self.count.traverse(&visit)?;
        self.deadline.traverse(&visit)?;
        visit.call(&self.finished)
    }
    fn __clear__(&mut self) {
        self.count = Number::Empty;
        self.deadline = Number::Empty;
        self.finished = None;
    }
}

#[pyclass(module = "progiter._native")]
struct Kernel {
    state: Option<Py<State>>,
    source: Option<Py<PyIterator>>,
    probe: Option<Py<PyAny>>,
    resumed: bool,
    exhausted: bool,
}

fn hook_error(py: Python<'_>, error: PyErr) -> PyErr {
    if error.is_instance_of::<PyStopIteration>(py) {
        let wrapped = PyRuntimeError::new_err("generator raised StopIteration");
        wrapped.set_cause(py, Some(error));
        wrapped
    } else {
        error
    }
}

impl Kernel {
    fn next_inner(&mut self, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        if self.exhausted { return Ok(None); }
        let state = self.state.as_ref().ok_or_else(|| PyRuntimeError::new_err("uninitialized kernel"))?.bind(py);
        if self.resumed {
            // Release borrows before calling user Python code. A probe can read
            // or update the state via its public descriptors.
            let finished = {
                let s = state.try_borrow()?;
                let flag = s.finished.as_ref().ok_or_else(|| PyAttributeError::new_err("uninitialized kernel state"))?.bind(py);
                if flag.as_ptr() == PyBool::new(py, false).as_ptr() { None } else { Some(flag.clone()) }
            };
            if let Some(flag) = finished {
                if flag.is_truthy()? { return Ok(None); }
            }
            let due = {
                let s = state.try_borrow()?;
                match (&s.count, &s.deadline) {
                    (Number::Small(n), Number::Small(d)) => Ok(*n >= *d),
                    _ => {
                        let n = s.count.object(py)?;
                        let d = s.deadline.object(py)?;
                        drop(s);
                        n.bind(py).ge(d.bind(py))
                    }
                }
            }?;
            if due {
                self.probe.as_ref().ok_or_else(|| PyRuntimeError::new_err("uninitialized kernel"))?.bind(py).call0()?;
            }
        }
        let mut source = self.source.as_ref().ok_or_else(|| PyRuntimeError::new_err("uninitialized kernel"))?.bind(py).clone();
        // PyIterator converts normal source exhaustion to None.
        let Some(item) = source.next().transpose()? else { return Ok(None); };
        let mut s = state.try_borrow_mut()?;
        if let Number::Small(ref mut n) = s.count {
            if let Some(next) = n.checked_add(1) {
                *n = next;
                self.resumed = true;
                return Ok(Some(item.unbind()));
            }
        }
        let count = s.count.object(py)?;
        drop(s);
        let one = 1i64.into_pyobject(py)?;
        // SAFETY: both arguments are live owned Python references, attached
        // to this interpreter. PyNumber_InPlaceAdd returns a new reference
        // or NULL with a Python exception. Preserve __iadd__ semantics.
        let incremented = unsafe {
            Bound::from_owned_ptr_or_err(py, ffi::PyNumber_InPlaceAdd(count.as_ptr(), one.as_ptr()))?
        };
        state.try_borrow_mut()?.count = Number::from_object(incremented);
        self.resumed = true;
        Ok(Some(item.unbind()))
    }

    fn advance(slf: &Bound<'_, Self>) -> PyResult<Option<Py<PyAny>>> {
        let py = slf.py();
        let mut this = slf.try_borrow_mut().map_err(|_| PyValueError::new_err("kernel already executing"))?;
        let result = this.next_inner(py).map_err(|error| hook_error(py, error));
        if !matches!(&result, Ok(Some(_))) { this.exhausted = true; }
        result
    }
}

#[pymethods]
impl Kernel {
    #[new]
    fn new(state: Py<State>, source: Bound<'_, PyAny>, probe: Py<PyAny>) -> PyResult<Self> {
        if !probe.bind(source.py()).is_callable() {
            return Err(PyTypeError::new_err("kernel requires native state and callable probe"));
        }
        Ok(Self { state: Some(state), source: Some(source.try_iter()?.unbind()), probe: Some(probe), resumed: false, exhausted: false })
    }
    fn __iter__(slf: PyRef<'_, Self>) -> PyRef<'_, Self> { slf }
    fn __next__(slf: &Bound<'_, Self>) -> PyResult<Option<Py<PyAny>>> { Self::advance(slf) }
    fn send(slf: &Bound<'_, Self>, _ignored: Py<PyAny>) -> PyResult<Py<PyAny>> {
        Self::advance(slf)?.ok_or_else(|| PyStopIteration::new_err(()))
    }
    fn __traverse__(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        visit.call(&self.state)?;
        visit.call(&self.source)?;
        visit.call(&self.probe)
    }
    fn __clear__(&mut self) {
        self.exhausted = true;
        self.state = None;
        self.source = None;
        self.probe = None;
    }
}

#[pymodule(gil_used = true)]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("KERNEL_ABI", 1)?;
    m.add("PYTHON_ABI", "cp310-abi3")?;
    m.add("IMPLEMENTATION", "rust-pyo3")?;
    m.add_class::<State>()?;
    m.add_class::<Kernel>()?;
    Ok(())
}
