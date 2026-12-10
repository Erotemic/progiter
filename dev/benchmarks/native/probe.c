/* Developer-only CPython iteration experiment, not an installed backend.
 * Compare generic Python attribute access to an optional C state layout.
 * The Python generator owns lifecycle and exception handling; this object
 * only implements the count-at-yield and resume-time probe protocol.
 */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <structmember.h>
#include <stddef.h>
#include <limits.h>

typedef struct {
    PyObject_HEAD
    PyObject *count, *deadline, *finished;
} State;

static int state_traverse(State *s, visitproc visit, void *arg) {
    Py_VISIT(s->count); Py_VISIT(s->deadline); Py_VISIT(s->finished);
    return 0;
}
static int state_clear(State *s) {
    Py_CLEAR(s->count); Py_CLEAR(s->deadline); Py_CLEAR(s->finished);
    return 0;
}
static void state_dealloc(State *s) {
    PyObject_GC_UnTrack(s); state_clear(s); Py_TYPE(s)->tp_free((PyObject *)s);
}
static PyMemberDef state_members[] = {
    {"_iter_idx", T_OBJECT_EX, offsetof(State, count), 0, NULL},
    {"_next_measure_idx", T_OBJECT_EX, offsetof(State, deadline), 0, NULL},
    {"finished", T_OBJECT_EX, offsetof(State, finished), 0, NULL},
    {NULL}
};
static PyTypeObject StateType = {
    PyVarObject_HEAD_INIT(NULL, 0)
    .tp_name = "_progiter_probe.NativeState",
    .tp_basicsize = sizeof(State),
    .tp_flags = Py_TPFLAGS_DEFAULT | Py_TPFLAGS_BASETYPE | Py_TPFLAGS_HAVE_GC,
    .tp_traverse = (traverseproc)state_traverse,
    .tp_clear = (inquiry)state_clear,
    .tp_dealloc = (destructor)state_dealloc,
    .tp_members = state_members,
    .tp_new = PyType_GenericNew,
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
    Py_XSETREF(n->object, Py_NewRef(value)); n->initialized = 1;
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
    Py_VISIT(s->count.object); Py_VISIT(s->deadline.object); Py_VISIT(s->finished);
    return 0;
}
static int int_state_clear(IntState *s) {
    Py_CLEAR(s->count.object); Py_CLEAR(s->deadline.object); Py_CLEAR(s->finished);
    s->count.initialized = s->deadline.initialized = 0;
    return 0;
}
static void int_state_dealloc(IntState *s) {
    PyObject_GC_UnTrack(s); int_state_clear(s); Py_TYPE(s)->tp_free((PyObject *)s);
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
static PyTypeObject IntStateType = {
    PyVarObject_HEAD_INIT(NULL, 0)
    .tp_name = "_progiter_probe.NativeIntState",
    .tp_basicsize = sizeof(IntState),
    .tp_flags = Py_TPFLAGS_DEFAULT | Py_TPFLAGS_BASETYPE | Py_TPFLAGS_HAVE_GC,
    .tp_traverse = (traverseproc)int_state_traverse,
    .tp_clear = (inquiry)int_state_clear,
    .tp_dealloc = (destructor)int_state_dealloc,
    .tp_members = int_state_members,
    .tp_getset = int_state_getset,
    .tp_new = PyType_GenericNew,
};

typedef struct {
    PyObject_HEAD
    PyObject *owner, *source, *probe, *one;
    PyObject *count_name, *deadline_name, *finished_name;
    int direct, resumed;
} Kernel;

static int kernel_traverse(Kernel *k, visitproc visit, void *arg) {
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
    PyObject_GC_UnTrack(k); kernel_clear(k); Py_TYPE(k)->tp_free((PyObject *)k);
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
        if (PyObject_TypeCheck(owner, &IntStateType)) direct = 2;
        else if (!PyObject_TypeCheck(owner, &StateType)) {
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
        Py_XSETREF(s->count, incremented);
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
static PyTypeObject KernelType = {
    PyVarObject_HEAD_INIT(NULL, 0)
    .tp_name = "_progiter_probe.Kernel",
    .tp_basicsize = sizeof(Kernel),
    .tp_flags = Py_TPFLAGS_DEFAULT | Py_TPFLAGS_HAVE_GC,
    .tp_traverse = (traverseproc)kernel_traverse,
    .tp_clear = (inquiry)kernel_clear,
    .tp_dealloc = (destructor)kernel_dealloc,
    .tp_iter = PyObject_SelfIter,
    .tp_iternext = (iternextfunc)kernel_next,
    .tp_methods = kernel_methods,
    .tp_init = (initproc)kernel_init,
    .tp_new = PyType_GenericNew,
};
static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_progiter_probe", "Developer-only native experiment", -1, NULL
};
PyMODINIT_FUNC PyInit__progiter_probe(void) {
    if (PyType_Ready(&StateType) < 0 || PyType_Ready(&IntStateType) < 0 ||
        PyType_Ready(&KernelType) < 0) return NULL;
    PyObject *m = PyModule_Create(&module);
    if (!m) return NULL;
    if (PyModule_AddObjectRef(m, "NativeState", (PyObject *)&StateType) < 0 ||
        PyModule_AddObjectRef(m, "NativeIntState", (PyObject *)&IntStateType) < 0 ||
        PyModule_AddObjectRef(m, "Kernel", (PyObject *)&KernelType) < 0) {
        Py_DECREF(m); return NULL;
    }
    return m;
}
