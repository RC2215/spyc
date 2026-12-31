/* Candidate: unmodified CPython. gdb loads this library and points the eval loop's dispatch table at tramp. */
#define Py_BUILD_CORE
#include "Python.h"
#include "pycore_interpframe.h"
#include <string.h>
#include <stddef.h>
void *orig[256]; long off_frame, off_next, off_op, off_sp; volatile int armed; char script[4096];
struct { _PyInterpreterFrame *frame; _Py_CODEUNIT *instr; _PyStackRef *sp; long op; } at;
__attribute__((noinline)) void table_stop(void) { __asm__ volatile("nop"); }
void table_hook(_PyInterpreterFrame *f, _Py_CODEUNIT *n, int op, _PyStackRef *sp) {
    static PyObject *known;
    if (f->owner == FRAME_OWNED_BY_INTERPRETER) return;
    PyObject *fn = _PyFrame_GetCode(f)->co_filename;
    if (fn != known) { if (known || !PyUnicode_EqualToUTF8(fn, script)) return; known = fn; }
    at.frame = f; at.instr = n; at.sp = sp; at.op = op; table_stop();
}
__asm__(".text\n.globl tramp\ntramp:\n mov armed@GOTPCREL(%rip),%rax\n cmpl $0,(%rax)\n je 1f\n"
 " mov off_frame@GOTPCREL(%rip),%rax\n mov (%rax),%rax\n mov (%rbp,%rax),%rdi\n"
 " mov off_next@GOTPCREL(%rip),%rax\n mov (%rax),%rax\n mov (%rbp,%rax),%rsi\n"
 " mov off_sp@GOTPCREL(%rip),%rax\n mov (%rax),%rax\n mov (%rbp,%rax),%rcx\n"
 " mov off_op@GOTPCREL(%rip),%rax\n mov (%rax),%rax\n movzbl (%rbp,%rax),%edx\n call table_hook@PLT\n"
 "1: mov off_op@GOTPCREL(%rip),%rax\n mov (%rax),%rax\n movzbl (%rbp,%rax),%eax\n mov orig@GOTPCREL(%rip),%rdx\n jmp *(%rdx,%rax,8)\n");
