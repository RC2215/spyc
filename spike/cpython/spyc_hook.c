/* SPyC experiment: tells gdb when the script reaches an instruction the user asked to stop at.
 *
 * Included once by Python/ceval.c, after ceval_macros.h. Every instruction of the eval loop already ends its
 * prologue with INSTRUCTION_STATS(op), which is empty in a normal build. Here it checks one flag. When gdb sets
 * the flag, spyc_instruction() decides, inside the process, whether this is a stop, and only then calls
 * spyc_stop(), where gdb has its one breakpoint. It only reads interpreter state and never allocates. The one thing it
 * keeps is a reference to the file names it has seen.
 */
#include <errno.h>
#include <limits.h>
#include <stdlib.h>

enum { SPYC_RUN, SPYC_INSTR, SPYC_LINE, SPYC_NEXT, SPYC_FINISH };
#define SPYC_MAX 32

/* Written by gdb. */
volatile int spyc_armed = 0;
volatile int spyc_mode = SPYC_INSTR;
volatile int spyc_breaks = 0;                    /* how many slots of spyc_break_line are used */
volatile int spyc_breaks_version = 1;            /* changes with every change of the breakpoints */
_PyInterpreterFrame *volatile spyc_from = NULL;  /* the frame NEXT and FINISH started in */
volatile int spyc_from_waits = 0;                /* it is a coroutine, so a yield in it is an await */
volatile int spyc_from_op = 0;                   /* the last instruction that started in it */
char spyc_root[PATH_MAX];                        /* the directory whose Python files are the user's */
char spyc_library[PATH_MAX];                     /* the standard library */
PyCodeObject *volatile spyc_extra[SPYC_MAX];     /* library functions the user entered */
int spyc_break_line[SPYC_MAX];
char spyc_break_file[SPYC_MAX][PATH_MAX];
volatile int spyc_into = 0;                      /* also stop in library functions, to enter one */

/* Read by gdb at a stop. */
struct {
    PyThreadState *tstate;
    _PyInterpreterFrame *frame;
    _Py_CODEUNIT *instr;
    _PyStackRef *stack_pointer;
    int op;
    int line;
    int breakpoint;  /* 1-based, 0 when the stop is a step */
    int entered;     /* the frame has just started, or gone on after a yield */
    long seen;       /* instructions checked so far */
} spyc_at;

/* What a file name means, worked out once. */
struct spyc_file {
    PyObject *name;
    int mine;
    int breaks_version;
    unsigned breaks;  /* a bit for each breakpoint in this file */
};

/* Where a frame was last seen. Without a frame, the next line is new even if it is the same one. */
struct spyc_place {
    _PyInterpreterFrame *frame;
    int line;
    int index;
};

static PyThreadState *spyc_main;  /* the thread that steps follow */

Py_NO_INLINE void
spyc_stop(void)
{
    __asm__ volatile("nop");
}

/* The real path of a code object's file, or an empty string when it has none. */
static void
spyc_path_of(PyObject *name, char *path)
{
    char text[PATH_MAX];
    size_t size = 0;
    path[0] = 0;
    if (!PyUnicode_Check(name) || !PyUnicode_IS_COMPACT(name)) {
        return;
    }
    /* UTF-8, written here because PyUnicode_AsUTF8 allocates. */
    for (Py_ssize_t i = 0; i < PyUnicode_GET_LENGTH(name); i++) {
        Py_UCS4 c = PyUnicode_READ_CHAR(name, i);
        if (size + 5 > sizeof(text)) {
            return;
        }
        if (c < 0x80) {
            text[size++] = (char)c;
        }
        else if (c >= 0xDC80 && c <= 0xDCFF) {
            text[size++] = (char)(c & 0xFF);  /* os.fsdecode() marks a byte that is not UTF-8 this way */
        }
        else {
            int more = c < 0x800 ? 1 : c < 0x10000 ? 2 : 3;
            text[size++] = (char)((0xFF00 >> (more + 1)) | (c >> (6 * more)));
            while (more--) {
                text[size++] = (char)(0x80 | ((c >> (6 * more)) & 0x3F));
            }
        }
    }
    text[size] = 0;

    int error = errno;
    static const char frozen[] = "<frozen ";
    if (strncmp(text, frozen, strlen(frozen)) == 0 && text[size - 1] == '>') {
        text[size - 1] = 0;
        for (char *dot = text; (dot = strchr(dot, '.')); ) {
            *dot = '/';
        }
        static const char *const endings[] = {".py", "/__init__.py"};
        char file[PATH_MAX];
        for (int i = 0; i < 2; i++) {
            int length = snprintf(file, sizeof(file), "%s/%s%s", spyc_library, text + strlen(frozen), endings[i]);
            if (length < (int)sizeof(file) && realpath(file, path)) {
                break;
            }
            path[0] = 0;
        }
    }
    else if (text[0] == '/' && !realpath(text, path)) {
        strcpy(path, text);  /* code that the script made, under a name of its own */
    }
    errno = error;
}

static int
spyc_is_mine(const char *path)
{
    size_t root = strlen(spyc_root);
    if (!path[0] || strncmp(path, spyc_root, root) != 0 || path[root] != '/') {
        return 0;
    }
    if (strstr(path + root, "/site-packages/")) {
        return 0;
    }
    /* A Python that is installed under the user's directory: lib/python3.15, and not lib/python_tools. */
    static const char python[] = "/lib/python";
    const char *found = strstr(path + root, python);
    return !found || !Py_ISDIGIT(found[strlen(python)]);
}

static struct spyc_file *
spyc_file_of(PyObject *name)
{
    enum { SIZE = 4096, TRIES = 8 };
    static struct spyc_file files[SIZE];
    struct spyc_file *file = NULL;
    for (int i = 0; i < TRIES; i++) {
        struct spyc_file *slot = &files[(((uintptr_t)name >> 4) + i) % SIZE];
        if (slot->name == name) {
            if (slot->breaks_version == spyc_breaks_version) {
                return slot;
            }
            file = slot;
            break;
        }
        if (!slot->name) {
            file = slot;
            break;
        }
    }
    if (!file) {
        file = &files[((uintptr_t)name >> 4) % SIZE];
    }

    char path[PATH_MAX];
    spyc_path_of(name, path);
    /* The reference keeps the address from becoming another name. */
    PyObject *old = file->name;
    file->name = Py_NewRef(name);
    file->mine = spyc_is_mine(path);
    file->breaks_version = spyc_breaks_version;
    file->breaks = 0;
    for (int i = 0; i < spyc_breaks; i++) {
        if (path[0] && strcmp(path, spyc_break_file[i]) == 0) {
            file->breaks |= 1u << i;
        }
    }
    Py_XDECREF(old);
    return file;
}

/* Called by gdb. */
int
spyc_is_user_file(PyObject *name)
{
    return spyc_file_of(name)->mine;
}

static int
spyc_in_scope(PyCodeObject *code, struct spyc_file *file)
{
    if (spyc_into || file->mine) {
        return 1;
    }
    for (int i = 0; i < SPYC_MAX && spyc_extra[i]; i++) {
        if (spyc_extra[i] == code) {
            return 1;
        }
    }
    return 0;
}

/* Whether steps can still stop in the thread they follow: it runs, and has a Python function of the user. */
static int
spyc_thread_goes_on(PyThreadState *wanted)
{
    int goes_on = 0;
    PyInterpreterState *interp = _PyInterpreterState_GET();
    _Py_FOR_EACH_TSTATE_BEGIN(interp, tstate) {
        if (tstate != wanted) {
            continue;
        }
        for (_PyInterpreterFrame *frame = tstate->current_frame; frame && !goes_on; frame = frame->previous) {
            if (frame->owner != FRAME_OWNED_BY_INTERPRETER) {
                PyCodeObject *code = _PyFrame_GetCode(frame);
                goes_on = spyc_in_scope(code, spyc_file_of(code->co_filename));
            }
        }
        break;
    }
    _Py_FOR_EACH_TSTATE_END(interp);
    return goes_on;
}

static int
spyc_line(PyCodeObject *code, int index)
{
    static PyCodeObject *cached;
    static PyCodeAddressRange range;
    if (cached != code) {
        _PyCode_InitAddressRange(code, &range);
        cached = code;
    }
    int line = _PyCode_CheckLineNumber(index * (int)sizeof(_Py_CODEUNIT), &range);
    if (line < 0) {
        _PyCode_InitAddressRange(code, &range);
    }
    return line;
}

/* Whether this is the first instruction of its line, and not a return to the middle of it. */
static int
spyc_begins_line(PyCodeObject *code, _Py_CODEUNIT *bytecode, int index, int line)
{
    while (index > 0 && bytecode[index - 1].op.code == EXTENDED_ARG) {
        index--;
    }
    int body = code->_co_firsttraceable + 1 + _PyOpcode_Caches[RESUME];
    return index <= body || spyc_line(code, index - 1) != line;
}

/* Whether a loop that is all on one line has started over. The loop of a comprehension is one step. */
static int
spyc_next_round(_Py_CODEUNIT *bytecode, int from, int to)
{
    if (to >= from) {
        return 0;
    }
    int jump = bytecode[from].op.code;
    if (jump != INSTRUMENTED_JUMP_BACKWARD && _PyOpcode_Deopt[jump] != JUMP_BACKWARD) {
        return 0;
    }
    for (int i = to; i < from; i += 1 + _PyOpcode_Caches[_PyOpcode_Deopt[bytecode[i].op.code]]) {
        int op = _PyOpcode_Deopt[bytecode[i].op.code];
        if (op == LIST_APPEND || op == SET_ADD || op == MAP_ADD) {
            return 0;
        }
    }
    return 1;
}

static int
spyc_find_break(struct spyc_file *file, int line)
{
    for (int i = 0; i < spyc_breaks; i++) {
        if ((file->breaks >> i & 1) && spyc_break_line[i] == line) {
            return i + 1;
        }
    }
    return 0;
}

static int
spyc_frame_is_running(_PyInterpreterFrame *frame, _PyInterpreterFrame *wanted, int at_entry)
{
    /* A frame's callers change only when it starts or goes on, so the answer holds until then. */
    static _PyInterpreterFrame *known, *known_wanted;
    if (!at_entry && frame == known && wanted == known_wanted) {
        return 1;
    }
    known = NULL;
    _PyInterpreterFrame *first = frame;
    for (; frame; frame = frame->previous) {
        if (frame == wanted) {
            known = first;
            known_wanted = wanted;
            return 1;
        }
    }
    return 0;
}

void
spyc_instruction(PyThreadState *tstate, _PyInterpreterFrame *frame, _Py_CODEUNIT *next_instr,
                 _PyStackRef *stack_pointer, int op)
{
    static struct spyc_place followed, other;

    spyc_at.seen++;
    /* EXTENDED_ARG is a part of the next instruction. */
    if (frame->owner == FRAME_OWNED_BY_INTERPRETER || op == EXTENDED_ARG) {
        return;
    }
    PyCodeObject *code = _PyFrame_GetCode(frame);
    struct spyc_file *file = spyc_file_of(code->co_filename);
    if (spyc_mode == SPYC_RUN && !file->breaks) {
        return;
    }
    int steps = spyc_in_scope(code, file);
    if (!steps && !file->breaks) {
        return;
    }
    if (steps && tstate != spyc_main) {
        if (!spyc_main || (tstate == tstate->interp->threads.main && !spyc_thread_goes_on(spyc_main))) {
            spyc_main = tstate;
            followed.frame = NULL;
        }
        else {
            steps = 0;
        }
    }
    /* In another thread, and in a library, only breakpoints stop. */
    int mode = steps ? spyc_mode : SPYC_RUN;
    if (mode == SPYC_RUN && !file->breaks) {
        return;
    }
    /* END_FOR is the one instruction that does not store instr_ptr. */
    _Py_CODEUNIT *instr = (op == END_FOR || op == INSTRUMENTED_END_FOR) ? next_instr - 1 : frame->instr_ptr;
    _Py_CODEUNIT *bytecode = _PyFrame_GetBytecode(frame);
    int index = (int)(instr - bytecode);

    int base = op == INSTRUMENTED_RESUME ? RESUME : _PyOpcode_Deopt[op];
    int starts = index <= code->_co_firsttraceable;
    int at_entry = starts || base == RESUME;
    int left = 0;
    int stepped_over = 0;
    if (mode == SPYC_NEXT || mode == SPYC_FINISH) {
        if (frame == spyc_from) {
            /* The same address starting over is another call: the first one has ended. */
            left = starts;
            if (!left) {
                spyc_from_op = op;
            }
        }
        else if (!spyc_frame_is_running(frame, spyc_from, at_entry)) {
            /* A coroutine that waits has not ended. Its frame is there as long as it can go on. */
            left = !(spyc_from_waits && (spyc_from_op == YIELD_VALUE || spyc_from_op == INSTRUMENTED_YIELD_VALUE));
        }
        stepped_over = frame != spyc_from && !left;
    }
    if (stepped_over && !file->breaks) {
        return;
    }
    int line = spyc_line(code, index);
    struct spyc_place *last = steps && !stepped_over ? &followed : &other;
    int new_line = 0;
    if (!at_entry && line > 0) {
        new_line = frame != last->frame || line != last->line || spyc_next_round(bytecode, last->index, index);
    }

    int breakpoint = new_line ? spyc_find_break(file, line) : 0;
    if (breakpoint && frame != last->frame && !spyc_begins_line(code, bytecode, index, line)) {
        breakpoint = 0;  /* coming back to the line from a call */
    }
    int stop = breakpoint;
    switch (mode) {
    case SPYC_INSTR:
        stop = 1;
        break;
    case SPYC_LINE:
        stop = new_line;
        break;
    case SPYC_NEXT:
    case SPYC_FINISH:
        if (left) {
            /* Never stop on RESUME: go on to the first instruction of a line. */
            stop = !at_entry;
            if (at_entry) {
                spyc_mode = SPYC_LINE;
            }
        }
        else if (frame == spyc_from && mode == SPYC_NEXT) {
            stop = new_line;
        }
        break;
    }

    if (line > 0 || frame != last->frame) {
        last->line = line;
    }
    last->frame = starts ? NULL : frame;
    last->index = index;
    if (stop) {
        followed = *last;
        spyc_main = tstate;
        spyc_at.tstate = tstate;
        spyc_at.frame = frame;
        spyc_at.instr = instr;
        spyc_at.stack_pointer = stack_pointer;
        spyc_at.op = op;
        spyc_at.line = line;
        spyc_at.breakpoint = breakpoint;
        spyc_at.entered = at_entry;
        spyc_stop();
    }
}
