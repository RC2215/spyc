/* SPyC experiment: tells gdb when the script reaches an instruction the user asked to stop at.
 *
 * Included once by Python/ceval.c, after ceval_macros.h. Every instruction of the eval loop already ends its
 * prologue with INSTRUCTION_STATS(op), which is empty in a normal build. Here it checks one flag. When gdb sets
 * the flag, spyc_instruction() decides, inside the process, whether this is a stop, and only then calls
 * spyc_stop(), where gdb has its one breakpoint. It only reads interpreter state and never allocates.
 */
enum { SPYC_RUN, SPYC_INSTR, SPYC_LINE, SPYC_NEXT, SPYC_FINISH };
#define SPYC_MAX 32

/* Written by gdb. */
volatile int spyc_armed = 0;
volatile int spyc_mode = SPYC_INSTR;
volatile int spyc_breaks = 0;                    /* how many slots of spyc_break_line are used */
_PyInterpreterFrame *volatile spyc_from = NULL;  /* the frame NEXT and FINISH started in */
char spyc_root[4096];                            /* the directory whose Python files are the user's */
char spyc_script[4096];                          /* the script, as its code objects name it */
PyCodeObject *volatile spyc_extra[SPYC_MAX];     /* library functions the user entered */
int spyc_break_line[SPYC_MAX];                   /* 0: free slot */
char spyc_break_file[SPYC_MAX][1024];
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

static PyThreadState *spyc_main;
static _PyInterpreterFrame *spyc_last_frame;
static int spyc_last_line;

Py_NO_INLINE void
spyc_stop(void)
{
    __asm__ volatile("nop");
}

static int
spyc_is_user_file(PyObject *filename)
{
    static PyObject *known[256];
    static char answer[256];
    unsigned slot = ((uintptr_t)filename >> 4) & 255;
    if (known[slot] == filename) {
        return answer[slot];
    }
    int mine = 0;
    if (PyUnicode_Check(filename) && PyUnicode_IS_COMPACT(filename)) {
        /* Reads the text in place. A name outside Latin-1 is compared by its script entry only. */
        if (PyUnicode_KIND(filename) == PyUnicode_1BYTE_KIND && PyUnicode_IS_ASCII(filename)) {
            const char *text = (const char *)PyUnicode_1BYTE_DATA(filename);
            size_t root = strlen(spyc_root);
            mine = strcmp(text, spyc_script) == 0
                || (root && strncmp(text, spyc_root, root) == 0 && text[root] == '/'
                    && !strstr(text + root, "/site-packages/") && !strstr(text + root, "/lib/python"));
        }
        else {
            mine = PyUnicode_EqualToUTF8(filename, spyc_script);
        }
    }
    /* The cache holds a pointer without a reference. Python keeps a module's file name alive as long as its code,
       and a stale entry can only be reached by code that reuses the same address. */
    known[slot] = filename;
    answer[slot] = (char)mine;
    return mine;
}

static int
spyc_in_scope(PyCodeObject *code)
{
    if (spyc_into || spyc_is_user_file(code->co_filename)) {
        return 1;
    }
    for (int i = 0; i < SPYC_MAX && spyc_extra[i]; i++) {
        if (spyc_extra[i] == code) {
            return 1;
        }
    }
    return 0;
}

static int
spyc_line(PyCodeObject *code, int offset)
{
    static PyCodeObject *cached;
    static PyCodeAddressRange range;
    if (cached != code) {
        _PyCode_InitAddressRange(code, &range);
        cached = code;
    }
    int line = _PyCode_CheckLineNumber(offset, &range);
    if (line < 0) {
        _PyCode_InitAddressRange(code, &range);
    }
    return line;
}

static int
spyc_find_break(PyCodeObject *code, int line)
{
    for (int i = 0; i < spyc_breaks; i++) {
        if (spyc_break_line[i] == line && PyUnicode_EqualToUTF8(code->co_filename, spyc_break_file[i])) {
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
    spyc_at.seen++;
    if (frame->owner == FRAME_OWNED_BY_INTERPRETER || (spyc_main && tstate != spyc_main)) {
        return;
    }
    PyCodeObject *code = _PyFrame_GetCode(frame);
    if (!spyc_in_scope(code)) {
        return;
    }
    spyc_main = tstate;
    int mode = spyc_mode;
    if (mode == SPYC_RUN && !spyc_breaks) {
        return;
    }
    /* END_FOR is the one instruction that does not store instr_ptr. */
    _Py_CODEUNIT *instr = (op == END_FOR || op == INSTRUMENTED_END_FOR) ? next_instr - 1 : frame->instr_ptr;
    int index = (int)(instr - _PyFrame_GetBytecode(frame));

    int base = op == INSTRUMENTED_RESUME ? RESUME : _PyOpcode_Deopt[op];
    int at_entry = index <= code->_co_firsttraceable || base == RESUME;
    int left = 0;
    int stepped_over = 0;
    if (mode == SPYC_NEXT || mode == SPYC_FINISH) {
        /* The same address starting over is another call: the first one has ended. */
        left = frame == spyc_from ? index <= code->_co_firsttraceable
                                  : !spyc_frame_is_running(frame, spyc_from, at_entry);
        stepped_over = frame != spyc_from && !left;
    }
    if (stepped_over && (at_entry || !spyc_breaks)) {
        return;
    }
    int line = spyc_line(code, index * (int)sizeof(_Py_CODEUNIT));
    int new_line = !at_entry && line > 0 && (frame != spyc_last_frame || line != spyc_last_line);

    int breakpoint = new_line ? spyc_find_break(code, line) : 0;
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

    /* A frame that is stepped over leaves the last position alone, unless it stops at a breakpoint.
       No last frame: the next line is new, even if it is the same one. */
    if (!stepped_over || stop) {
        spyc_last_frame = at_entry ? NULL : frame;
        if (!at_entry && line > 0) {
            spyc_last_line = line;
        }
    }
    if (stop) {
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
