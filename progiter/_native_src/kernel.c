/* Optional CPython kernel. The Python engine owns scheduling, rendering,
 * and lifecycle; this module owns only hot state and source iteration.
 * CPython 3.10+ limited API; conventional GIL builds only. */
#define PY_SSIZE_T_CLEAN
#ifndef Py_LIMITED_API
#define Py_LIMITED_API 0x030A0000
#endif
#if Py_LIMITED_API != 0x030A0000
#error "ProgIter requires the CPython 3.10 limited API"
#endif
#include <Python.h>
#include <limits.h>

#ifdef Py_GIL_DISABLED
#error "ProgIter native kernel requires a conventional GIL-enabled CPython build"
#endif

typedef struct {
    long long value;
    PyObject *object;
    int initialized;
} Number;

typedef struct {
    PyObject_HEAD
    Number count, deadline;
    PyObject *finished;
} State;

typedef struct {
    PyObject_HEAD
    State *state;
    PyObject *source, *probe, *one;
    int resumed, exhausted, initialized, running;
} Kernel;

typedef struct {
    PyTypeObject *state_type;
    PyTypeObject *kernel_type;
} ModuleState;

/* Py_XSETREF is not available throughout the 3.10 limited API. */
static void replace_ref(PyObject **slot, PyObject *value) {
    PyObject *old = *slot;
    *slot = value;
    Py_XDECREF(old);
}

static int number_set(Number *n, PyObject *value) {
    if (!value) {
        PyErr_SetString(PyExc_AttributeError, "cannot delete kernel state");
        return -1;
    }
    if (PyLong_CheckExact(value)) {
        int overflow = 0;
        long long v = PyLong_AsLongLongAndOverflow(value, &overflow);
        if (PyErr_Occurred()) return -1;
        if (!overflow) {
            n->value = v;
            n->initialized = 1;
            Py_CLEAR(n->object);
            return 0;
        }
    }
    n->initialized = 1;
    replace_ref(&n->object, Py_NewRef(value));
    return 0;
}

static PyObject *number_get(Number *n) {
    if (!n->initialized) {
        PyErr_SetString(PyExc_AttributeError, "uninitialized kernel state");
        return NULL;
    }
    if (n->object) return Py_NewRef(n->object);
    return PyLong_FromLongLong(n->value);
}

static PyObject *get_count(State *s, void *closure) { return number_get(&s->count); }
static PyObject *get_deadline(State *s, void *closure) { return number_get(&s->deadline); }
static int set_count(State *s, PyObject *v, void *closure) { return number_set(&s->count, v); }
static int set_deadline(State *s, PyObject *v, void *closure) { return number_set(&s->deadline, v); }
static PyObject *get_finished(State *s, void *closure) {
    if (!s->finished) {
        PyErr_SetString(PyExc_AttributeError, "uninitialized kernel state");
        return NULL;
    }
    return Py_NewRef(s->finished);
}
static int set_finished(State *s, PyObject *v, void *closure) {
    if (!v) {
        PyErr_SetString(PyExc_AttributeError, "cannot delete kernel state");
        return -1;
    }
    replace_ref(&s->finished, Py_NewRef(v));
    return 0;
}
static int state_init(State *s, PyObject *args, PyObject *kwds) {
    PyObject *count, *deadline, *finished;
    static char *names[] = {"count", "deadline", "finished", NULL};
    if (!PyArg_ParseTupleAndKeywords(args, kwds, "OOO:State", names,
                                    &count, &deadline, &finished)) return -1;
    if (number_set(&s->count, count) < 0 || number_set(&s->deadline, deadline) < 0)
        return -1;
    return set_finished(s, finished, NULL);
}
static int state_traverse(State *s, visitproc visit, void *arg) {
    Py_VISIT(Py_TYPE(s));
    Py_VISIT(s->count.object); Py_VISIT(s->deadline.object); Py_VISIT(s->finished);
    return 0;
}
static int state_clear(State *s) {
    s->count.initialized = s->deadline.initialized = 0;
    Py_CLEAR(s->count.object); Py_CLEAR(s->deadline.object); Py_CLEAR(s->finished);
    return 0;
}
static void state_dealloc(State *s) {
    PyTypeObject *type = Py_TYPE(s);
    PyObject_GC_UnTrack(s);
    state_clear(s);
    ((freefunc)PyType_GetSlot(type, Py_tp_free))((PyObject *)s);
    Py_DECREF(type);
}
static PyGetSetDef state_getset[] = {
    {"count", (getter)get_count, (setter)set_count, NULL, NULL},
    {"deadline", (getter)get_deadline, (setter)set_deadline, NULL, NULL},
    {"finished", (getter)get_finished, (setter)set_finished, NULL, NULL},
    {NULL}
};
static PyType_Slot state_slots[] = {
    {Py_tp_new, PyType_GenericNew}, {Py_tp_init, state_init},
    {Py_tp_dealloc, state_dealloc}, {Py_tp_traverse, state_traverse},
    {Py_tp_clear, state_clear}, {Py_tp_getset, state_getset}, {0, NULL}
};
static PyType_Spec state_spec = {
    "progiter._native.State", sizeof(State), 0,
    Py_TPFLAGS_DEFAULT | Py_TPFLAGS_HAVE_GC, state_slots
};

static int kernel_traverse(Kernel *k, visitproc visit, void *arg) {
    Py_VISIT(Py_TYPE(k));
    Py_VISIT(k->state); Py_VISIT(k->source); Py_VISIT(k->probe); Py_VISIT(k->one);
    return 0;
}
static int kernel_clear(Kernel *k) {
    k->exhausted = 1;
    Py_CLEAR(k->state); Py_CLEAR(k->source); Py_CLEAR(k->probe); Py_CLEAR(k->one);
    return 0;
}
static void kernel_dealloc(Kernel *k) {
    PyTypeObject *type = Py_TYPE(k);
    PyObject_GC_UnTrack(k);
    kernel_clear(k);
    ((freefunc)PyType_GetSlot(type, Py_tp_free))((PyObject *)k);
    Py_DECREF(type);
}
static int kernel_init(Kernel *k, PyObject *args, PyObject *kwds) {
    PyObject *state, *source, *probe;
    static char *names[] = {"state", "source", "probe", NULL};
    if (!PyArg_ParseTupleAndKeywords(args, kwds, "OOO:Kernel", names,
                                    &state, &source, &probe)) return -1;
    if (k->initialized) {
        PyErr_SetString(PyExc_RuntimeError, "cannot reinitialize a kernel");
        return -1;
    }
    ModuleState *m = PyType_GetModuleState(Py_TYPE(k));
    if (!m) return -1;
    if (Py_TYPE(state) != m->state_type || !PyCallable_Check(probe)) {
        PyErr_SetString(PyExc_TypeError, "kernel requires native state and callable probe");
        return -1;
    }
    k->initialized = 1;
    k->state = (State *)Py_NewRef(state);
    k->source = PyObject_GetIter(source);
    if (!k->source) return -1;
    k->probe = Py_NewRef(probe);
    k->one = PyLong_FromLong(1);
    return k->one ? 0 : -1;
}

/* StopIteration from a hook is not source exhaustion. Preserve the original
 * exception as cause, as the Python generator does under PEP 479. */
static PyObject *hook_error(void) {
    if (PyErr_ExceptionMatches(PyExc_StopIteration)) {
        PyObject *type = NULL, *value = NULL, *traceback = NULL;
        PyErr_Fetch(&type, &value, &traceback);
        PyErr_NormalizeException(&type, &value, &traceback);
        if (value && traceback) PyException_SetTraceback(value, traceback);
        PyObject *error = PyObject_CallFunction(PyExc_RuntimeError, "s", "generator raised StopIteration");
        if (error) {
            if (value) {
                PyException_SetCause(error, Py_NewRef(value));
                PyException_SetContext(error, Py_NewRef(value));
            }
            PyErr_SetObject(PyExc_RuntimeError, error);
            Py_DECREF(error);
        }
        Py_XDECREF(type); Py_XDECREF(value); Py_XDECREF(traceback);
    }
    return NULL;
}

static PyObject *kernel_next_inner(Kernel *k) {
    if (k->exhausted) return NULL;
    if (!k->source || !k->state || !k->probe || !k->one) {
        PyErr_SetString(PyExc_RuntimeError, "uninitialized kernel");
        return NULL;
    }
    State *s = k->state;
    if (k->resumed) {
        int done = 0, due;
        if (s->finished != Py_False) {
            PyObject *finished = get_finished(s, NULL);
            if (!finished) goto hook_failed;
            done = PyObject_IsTrue(finished);
            Py_DECREF(finished);
        }
        if (done < 0) goto hook_failed;
        if (done) { k->exhausted = 1; return NULL; }
        if (s->count.initialized && s->deadline.initialized &&
                !s->count.object && !s->deadline.object) {
            due = s->count.value >= s->deadline.value;
        } else {
            PyObject *count = number_get(&s->count);
            if (!count) goto hook_failed;
            PyObject *deadline = number_get(&s->deadline);
            if (!deadline) { Py_DECREF(count); goto hook_failed; }
            due = PyObject_RichCompareBool(count, deadline, Py_GE);
            Py_DECREF(count); Py_DECREF(deadline);
            if (due < 0) goto hook_failed;
        }
        if (due) {
            PyObject *result = PyObject_CallNoArgs(k->probe);
            if (!result) goto hook_failed;
            Py_DECREF(result);
        }
    }
    PyObject *item = PyIter_Next(k->source);
    if (!item) { k->exhausted = 1; return NULL; }
    if (s->count.initialized && !s->count.object && s->count.value < LLONG_MAX) {
        s->count.value++;
    } else {
        PyObject *count = number_get(&s->count);
        if (!count) { Py_DECREF(item); goto hook_failed; }
        PyObject *incremented = PyNumber_InPlaceAdd(count, k->one);
        Py_DECREF(count);
        if (!incremented) { Py_DECREF(item); goto hook_failed; }
        int ok = number_set(&s->count, incremented);
        Py_DECREF(incremented);
        if (ok < 0) { Py_DECREF(item); goto hook_failed; }
    }
    k->resumed = 1;
    return item;
hook_failed:
    k->exhausted = 1;
    return hook_error();
}

static PyObject *kernel_next(Kernel *k) {
    if (k->running) {
        PyErr_SetString(PyExc_ValueError, "kernel already executing");
        return NULL;
    }
    k->running = 1;
    PyObject *result = kernel_next_inner(k);
    k->running = 0;
    return result;
}

static PyObject *kernel_send(Kernel *k, PyObject *ignored) {
    (void)ignored;
    PyObject *result = kernel_next(k);
    if (!result && !PyErr_Occurred()) PyErr_SetNone(PyExc_StopIteration);
    return result;
}
static PyMethodDef kernel_methods[] = {
    {"send", (PyCFunction)kernel_send, METH_O, NULL}, {NULL}
};
static PyType_Slot kernel_slots[] = {
    {Py_tp_new, PyType_GenericNew}, {Py_tp_init, kernel_init},
    {Py_tp_dealloc, kernel_dealloc}, {Py_tp_traverse, kernel_traverse},
    {Py_tp_clear, kernel_clear}, {Py_tp_iter, PyObject_SelfIter},
    {Py_tp_iternext, kernel_next}, {Py_tp_methods, kernel_methods}, {0, NULL}
};
static PyType_Spec kernel_spec = {
    "progiter._native.Kernel", sizeof(Kernel), 0,
    Py_TPFLAGS_DEFAULT | Py_TPFLAGS_HAVE_GC, kernel_slots
};

/* Heap types belong to each module instance, not process-global static types. */
static int module_traverse(PyObject *module, visitproc visit, void *arg) {
    ModuleState *m = PyModule_GetState(module);
    Py_VISIT(m->state_type); Py_VISIT(m->kernel_type);
    return 0;
}
static int module_clear(PyObject *module) {
    ModuleState *m = PyModule_GetState(module);
    Py_CLEAR(m->state_type); Py_CLEAR(m->kernel_type);
    return 0;
}
static int module_exec(PyObject *module) {
    ModuleState *m = PyModule_GetState(module);
    m->state_type = (PyTypeObject *)PyType_FromModuleAndSpec(module, &state_spec, NULL);
    if (!m->state_type) return -1;
    m->kernel_type = (PyTypeObject *)PyType_FromModuleAndSpec(module, &kernel_spec, NULL);
    if (!m->kernel_type) return -1;
    if (PyModule_AddIntConstant(module, "KERNEL_ABI", 1) < 0 ||
        PyModule_AddStringConstant(module, "IMPLEMENTATION", "c") < 0 ||
        PyModule_AddStringConstant(module, "PYTHON_ABI", "cp310-abi3") < 0) return -1;
    if (PyModule_AddObjectRef(module, "State", (PyObject *)m->state_type) < 0 ||
        PyModule_AddObjectRef(module, "Kernel", (PyObject *)m->kernel_type) < 0) return -1;
    return 0;
}
static PyModuleDef_Slot module_slots[] = {
    {Py_mod_exec, module_exec},
    /* Slots introduced after 3.10 cannot be emitted into a cp310-abi3
     * binary. Isolated subinterpreter support is not qualified. */
    {0, NULL}
};
static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_native", "Optional ProgIter iteration kernel",
    sizeof(ModuleState), NULL, module_slots, module_traverse, module_clear, NULL
};
PyMODINIT_FUNC PyInit__native(void) { return PyModuleDef_Init(&module); }
