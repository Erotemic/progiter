/* Developer-only CPython iteration experiment, not an installed backend.
 * Compare generic Python attribute access to an optional C state layout.
 * The Python generator owns lifecycle and exception handling; this object
 * only implements the count-at-yield and resume-time probe protocol.
 */
#define PY_SSIZE_T_CLEAN
#ifndef Py_LIMITED_API
#define Py_LIMITED_API 0x030A0000
#endif
#if Py_LIMITED_API != 0x030A0000
#error "ProgIter probes require the CPython 3.10 limited API"
#endif
#include <Python.h>
#include <structmember.h>
#include <stddef.h>
#include <limits.h>

typedef struct {
    PyTypeObject *state_type, *int_state_type, *kernel_type;
} ModuleState;

static void replace_ref(PyObject **slot, PyObject *value) {
    PyObject *old = *slot;
    *slot = value;
    Py_XDECREF(old);
}

static void free_instance(PyObject *obj) {
    PyTypeObject *type = Py_TYPE(obj);
    ((freefunc)PyType_GetSlot(type, Py_tp_free))(obj);
    Py_DECREF(type);
}

typedef struct {
    PyObject_HEAD
    PyObject *count, *deadline, *finished;
} State;

static int state_traverse(State *s, visitproc visit, void *arg) {
    Py_VISIT(Py_TYPE(s));
    Py_VISIT(s->count); Py_VISIT(s->deadline); Py_VISIT(s->finished);
    return 0;
}
static int state_clear(State *s) {
    Py_CLEAR(s->count); Py_CLEAR(s->deadline); Py_CLEAR(s->finished);
    return 0;
}
static void state_dealloc(State *s) {
    PyObject_GC_UnTrack(s); state_clear(s); free_instance((PyObject *)s);
}
static PyMemberDef state_members[] = {
    {"_iter_idx", T_OBJECT_EX, offsetof(State, count), 0, NULL},
    {"_next_measure_idx", T_OBJECT_EX, offsetof(State, deadline), 0, NULL},
    {"finished", T_OBJECT_EX, offsetof(State, finished), 0, NULL},
    {NULL}
};
static PyType_Slot StateType_slots[] = {
    {Py_tp_traverse, state_traverse},
    {Py_tp_clear, state_clear},
    {Py_tp_dealloc, state_dealloc},
    {Py_tp_members, state_members},
    {Py_tp_new, PyType_GenericNew},
    {0, NULL}
};
static PyType_Spec StateType_spec = {
    "_progiter_probe.NativeState", sizeof(State), 0,
    Py_TPFLAGS_DEFAULT | Py_TPFLAGS_BASETYPE | Py_TPFLAGS_HAVE_GC, StateType_slots
};

/* Second state experiment: keep exact machine-sized Python integers in a
 * C field, materializing a PyLong only at Python observation opportunities.
 * Non-exact or out-of-range values fall back to Python objects, including
 * arbitrary precision counts and the LLONG_MAX increment boundary. */
typedef struct {
    long long value;
    PyObject *object;
    int initialized;
} Number;

typedef struct {
    PyObject_HEAD
    Number count, deadline;
    PyObject *finished;
} IntState;

static int number_set(Number *n, PyObject *value) {
    if (!value) {
        Py_CLEAR(n->object); n->initialized = 0;
        return 0;
    }
    if (PyLong_CheckExact(value)) {
        int overflow = 0;
        long long v = PyLong_AsLongLongAndOverflow(value, &overflow);
        if (PyErr_Occurred()) return -1;
        if (!overflow) {
            Py_CLEAR(n->object); n->value = v; n->initialized = 1;
            return 0;
        }
    }
    replace_ref(&n->object, Py_NewRef(value)); n->initialized = 1;
    return 0;
}
static PyObject *number_get(Number *n) {
    if (!n->initialized) {
        PyErr_SetString(PyExc_AttributeError, "uninitialized native integer state");
        return NULL;
    }
    if (n->object) return Py_NewRef(n->object);
    return PyLong_FromLongLong(n->value);
}
static PyObject *get_count(IntState *s, void *closure) { return number_get(&s->count); }
static PyObject *get_deadline(IntState *s, void *closure) { return number_get(&s->deadline); }
static int set_count(IntState *s, PyObject *v, void *closure) { return number_set(&s->count, v); }
static int set_deadline(IntState *s, PyObject *v, void *closure) { return number_set(&s->deadline, v); }
static int int_state_traverse(IntState *s, visitproc visit, void *arg) {
    Py_VISIT(Py_TYPE(s));
    Py_VISIT(s->count.object); Py_VISIT(s->deadline.object); Py_VISIT(s->finished);
    return 0;
}
static int int_state_clear(IntState *s) {
    Py_CLEAR(s->count.object); Py_CLEAR(s->deadline.object); Py_CLEAR(s->finished);
    s->count.initialized = s->deadline.initialized = 0;
    return 0;
}
static void int_state_dealloc(IntState *s) {
    PyObject_GC_UnTrack(s); int_state_clear(s); free_instance((PyObject *)s);
}
static PyMemberDef int_state_members[] = {
    {"finished", T_OBJECT_EX, offsetof(IntState, finished), 0, NULL},
    {NULL}
};
static PyGetSetDef int_state_getset[] = {
    {"_iter_idx", (getter)get_count, (setter)set_count, NULL, NULL},
    {"_next_measure_idx", (getter)get_deadline, (setter)set_deadline, NULL, NULL},
    {NULL}
};
static PyType_Slot IntStateType_slots[] = {
    {Py_tp_traverse, int_state_traverse},
    {Py_tp_clear, int_state_clear},
    {Py_tp_dealloc, int_state_dealloc},
    {Py_tp_members, int_state_members},
    {Py_tp_getset, int_state_getset},
    {Py_tp_new, PyType_GenericNew},
    {0, NULL}
};
static PyType_Spec IntStateType_spec = {
    "_progiter_probe.NativeIntState", sizeof(IntState), 0,
    Py_TPFLAGS_DEFAULT | Py_TPFLAGS_BASETYPE | Py_TPFLAGS_HAVE_GC, IntStateType_slots
};

typedef struct {
    PyObject_HEAD
    PyObject *owner, *source, *probe, *one;
    PyObject *count_name, *deadline_name, *finished_name;
    int direct, resumed;
} Kernel;

static int kernel_traverse(Kernel *k, visitproc visit, void *arg) {
    Py_VISIT(Py_TYPE(k));
    Py_VISIT(k->owner); Py_VISIT(k->source); Py_VISIT(k->probe); Py_VISIT(k->one);
    Py_VISIT(k->count_name); Py_VISIT(k->deadline_name); Py_VISIT(k->finished_name);
    return 0;
}
static int kernel_clear(Kernel *k) {
    Py_CLEAR(k->owner); Py_CLEAR(k->source); Py_CLEAR(k->probe); Py_CLEAR(k->one);
    Py_CLEAR(k->count_name); Py_CLEAR(k->deadline_name); Py_CLEAR(k->finished_name);
    return 0;
}
static void kernel_dealloc(Kernel *k) {
    PyObject_GC_UnTrack(k); kernel_clear(k); free_instance((PyObject *)k);
}

static int kernel_init(Kernel *k, PyObject *args, PyObject *kwds) {
    PyObject *owner, *source, *probe;
    int direct = 0;
    static char *names[] = {"owner", "source", "probe", "direct", NULL};
    if (!PyArg_ParseTupleAndKeywords(args, kwds, "OOO|p", names,
                                    &owner, &source, &probe, &direct)) return -1;
    if (k->owner != NULL) {
        PyErr_SetString(PyExc_RuntimeError, "cannot reinitialize a kernel");
        return -1;
    }
    if (direct) {
        ModuleState *m = PyType_GetModuleState(Py_TYPE(k));
        if (!m) return -1;
        if (PyObject_TypeCheck(owner, m->int_state_type)) direct = 2;
        else if (!PyObject_TypeCheck(owner, m->state_type)) {
            PyErr_SetString(PyExc_TypeError, "direct kernel requires native state");
            return -1;
        }
    }
    if (!PyCallable_Check(probe)) {
        PyErr_SetString(PyExc_TypeError, "probe must be callable");
        return -1;
    }
    k->owner = Py_NewRef(owner);
    k->source = PyObject_GetIter(source);
    k->probe = Py_NewRef(probe);
    k->one = PyLong_FromLong(1);
    k->count_name = PyUnicode_InternFromString("_iter_idx");
    k->deadline_name = PyUnicode_InternFromString("_next_measure_idx");
    k->finished_name = PyUnicode_InternFromString("finished");
    k->direct = direct;
    return (k->source && k->one && k->count_name && k->deadline_name && k->finished_name) ? 0 : -1;
}

/* StopIteration from user hooks is not source exhaustion. Make it an error
 * instead of accidentally returning a successful terminal record from
 * yield from. Match PEP 479's external exception class and causal chain. */
static PyObject *hook_error(void) {
    if (PyErr_ExceptionMatches(PyExc_StopIteration)) {
        PyObject *type = NULL, *value = NULL, *traceback = NULL;
        PyErr_Fetch(&type, &value, &traceback);
        PyErr_NormalizeException(&type, &value, &traceback);
        if (value && traceback) PyException_SetTraceback(value, traceback);
        PyObject *error = PyObject_CallFunction(PyExc_RuntimeError, "s", "generator raised StopIteration");
        if (error) {
            if (value) PyException_SetCause(error, Py_NewRef(value));
            PyErr_SetObject(PyExc_RuntimeError, error);
            Py_DECREF(error);
        }
        Py_XDECREF(type); Py_XDECREF(value); Py_XDECREF(traceback);
    }
    return NULL;
}

static PyObject *field(Kernel *k, PyObject *name, PyObject *direct_value) {
    if (k->direct != 1) return PyObject_GetAttr(k->owner, name);
    if (direct_value == NULL) {
        PyErr_SetString(PyExc_AttributeError, "uninitialized native state");
        return NULL;
    }
    return Py_NewRef(direct_value);
}

static PyObject *kernel_next(Kernel *k) {
    if (!k->source || !k->owner) {
        PyErr_SetString(PyExc_RuntimeError, "uninitialized kernel");
        return NULL;
    }
    State *s = k->direct == 1 ? (State *)k->owner : NULL;
    IntState *i = k->direct == 2 ? (IntState *)k->owner : NULL;
    if (k->resumed) {
        int done, due;
        /* Fast direct-state case reads the current Python values; user code
         * may have updated them while the enclosing generator was suspended. */
        if ((s && s->finished == Py_False) || (i && i->finished == Py_False)) {
            done = 0;
        } else {
            PyObject *finished = field(k, k->finished_name, s ? s->finished : NULL);
            if (!finished) return hook_error();
            done = PyObject_IsTrue(finished);
            Py_DECREF(finished);
        }
        if (done < 0) return hook_error();
        if (done) return NULL;
        if (i && i->count.initialized && i->deadline.initialized &&
                !i->count.object && !i->deadline.object) {
            due = i->count.value >= i->deadline.value;
        } else {
            PyObject *count = field(k, k->count_name, s ? s->count : NULL);
            if (!count) return hook_error();
            PyObject *deadline = field(k, k->deadline_name, s ? s->deadline : NULL);
            if (!deadline) { Py_DECREF(count); return hook_error(); }
            due = PyObject_RichCompareBool(count, deadline, Py_GE);
            Py_DECREF(count); Py_DECREF(deadline);
            if (due < 0) return hook_error();
        }
        if (due) {
            PyObject *result = PyObject_CallNoArgs(k->probe);
            if (!result) return hook_error();
            Py_DECREF(result);
        }
    }
    PyObject *item = PyIter_Next(k->source);
    if (!item) return NULL;
    if (i && i->count.initialized && !i->count.object && i->count.value < LLONG_MAX) {
        i->count.value++;
        k->resumed = 1;
        return item;
    }
    PyObject *count = field(k, k->count_name, s ? s->count : NULL);
    if (!count) { Py_DECREF(item); return hook_error(); }
    PyObject *incremented = PyNumber_InPlaceAdd(count, k->one);
    Py_DECREF(count);
    if (!incremented) { Py_DECREF(item); return hook_error(); }
    if (s) {
        replace_ref(&s->count, incremented);
    } else {
        int ok = PyObject_SetAttr(k->owner, k->count_name, incremented);
        Py_DECREF(incremented);
        if (ok < 0) { Py_DECREF(item); return hook_error(); }
    }
    k->resumed = 1;
    return item;
}

/* The original generator ignores values sent by its caller. The enclosing
 * generator delegates send(non-None) to this method; it owns close/throw. */
static PyObject *kernel_send(Kernel *k, PyObject *ignored) {
    (void)ignored;
    PyObject *result = kernel_next(k);
    if (!result && !PyErr_Occurred()) PyErr_SetNone(PyExc_StopIteration);
    return result;
}
static PyMethodDef kernel_methods[] = {
    {"send", (PyCFunction)kernel_send, METH_O, NULL},
    {NULL}
};
static PyType_Slot KernelType_slots[] = {
    {Py_tp_traverse, kernel_traverse},
    {Py_tp_clear, kernel_clear},
    {Py_tp_dealloc, kernel_dealloc},
    {Py_tp_iter, PyObject_SelfIter},
    {Py_tp_iternext, kernel_next},
    {Py_tp_methods, kernel_methods},
    {Py_tp_init, kernel_init},
    {Py_tp_new, PyType_GenericNew},
    {0, NULL}
};
static PyType_Spec KernelType_spec = {
    "_progiter_probe.Kernel", sizeof(Kernel), 0,
    Py_TPFLAGS_DEFAULT | Py_TPFLAGS_HAVE_GC, KernelType_slots
};
static int module_traverse(PyObject *module, visitproc visit, void *arg) {
    ModuleState *m = PyModule_GetState(module);
    Py_VISIT(m->state_type); Py_VISIT(m->int_state_type); Py_VISIT(m->kernel_type);
    return 0;
}
static int module_clear(PyObject *module) {
    ModuleState *m = PyModule_GetState(module);
    Py_CLEAR(m->state_type); Py_CLEAR(m->int_state_type); Py_CLEAR(m->kernel_type);
    return 0;
}
static int module_exec(PyObject *module) {
    ModuleState *m = PyModule_GetState(module);
    m->state_type = (PyTypeObject *)PyType_FromModuleAndSpec(module, &StateType_spec, NULL);
    if (!m->state_type) return -1;
    m->int_state_type = (PyTypeObject *)PyType_FromModuleAndSpec(module, &IntStateType_spec, NULL);
    if (!m->int_state_type) return -1;
    m->kernel_type = (PyTypeObject *)PyType_FromModuleAndSpec(module, &KernelType_spec, NULL);
    if (!m->kernel_type) return -1;
    if (PyModule_AddObjectRef(module, "NativeState", (PyObject *)m->state_type) < 0 ||
        PyModule_AddObjectRef(module, "NativeIntState", (PyObject *)m->int_state_type) < 0 ||
        PyModule_AddObjectRef(module, "Kernel", (PyObject *)m->kernel_type) < 0 ||
        PyModule_AddStringConstant(module, "PYTHON_ABI", "cp310-abi3") < 0) return -1;
    return 0;
}
static PyModuleDef_Slot module_slots[] = {{Py_mod_exec, module_exec}, {0, NULL}};
static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_progiter_probe", "Developer-only native experiment",
    sizeof(ModuleState), NULL, module_slots, module_traverse, module_clear, NULL
};
PyMODINIT_FUNC PyInit__progiter_probe(void) { return PyModuleDef_Init(&module); }
