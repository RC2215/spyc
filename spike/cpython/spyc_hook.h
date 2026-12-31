/* SPyC experiment: one check per bytecode instruction, idle unless gdb arms it. */
#ifndef SPYC_HOOK_H
#define SPYC_HOOK_H
extern volatile int spyc_armed;
void spyc_instruction(PyThreadState *tstate, _PyInterpreterFrame *frame,
                      _Py_CODEUNIT *next_instr, _PyStackRef *stack_pointer, int op);
#undef INSTRUCTION_STATS
#define INSTRUCTION_STATS(op) \
    do { if (spyc_armed) spyc_instruction(tstate, frame, next_instr, stack_pointer, op); } while (0)
#endif
