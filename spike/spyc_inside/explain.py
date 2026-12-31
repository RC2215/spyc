"""A few hand-written sentences, enough to try the screens. Not the product's explanations."""

OPS = {
    'BINARY_OP': 'Takes two values, applies the operator and pushes the result.',
    'BUILD_LIST': 'Makes a list from the values on top of the stack.',
    'BUILD_MAP': 'Makes a dict from the key and value pairs on top of the stack.',
    'BUILD_STRING': 'Joins the strings on top of the stack: this is how an f-string ends.',
    'BUILD_TUPLE': 'Makes a tuple from the values on top of the stack.',
    'CALL': 'Calls the function under its arguments and pushes what it returns.',
    'CALL_FUNCTION_EX': 'Calls a function with *args or **kwargs.',
    'CALL_KW': 'Calls a function with keyword arguments. Their names are the tuple on top of the stack.',
    'CHECK_EXC_MATCH': 'Tests whether the exception matches the class in "except".',
    'COMPARE_OP': 'Compares two values and pushes the answer.',
    'CONTAINS_OP': 'Runs "in" or "not in" and pushes True or False.',
    'END_FOR': 'The loop is over: drops the value left by the iterator.',
    'FORMAT_SIMPLE': 'Turns a value into text for an f-string.',
    'FOR_ITER': 'Asks the iterator for the next value. When there is none, jumps past the loop.',
    'GET_ITER': 'Replaces the value with an iterator over it.',
    'IMPORT_FROM': 'Reads one name from the module on top of the stack.',
    'IMPORT_NAME': 'Imports a module and pushes it.',
    'JUMP_BACKWARD': 'Goes back to the start of the loop.',
    'LIST_APPEND': 'Adds the value to the list that a comprehension is building.',
    'LOAD_ATTR': 'Replaces an object with one of its attributes.',
    'LOAD_CONST': 'Pushes a constant that the compiler stored with the code.',
    'LOAD_FAST': 'Pushes a local variable. Locals are an array: no dict lookup.',
    'LOAD_FAST_BORROW': 'Pushes a local variable without counting a new reference, because the variable outlives it.',
    'LOAD_GLOBAL': 'Looks a name up in the module, then in the builtins.',
    'LOAD_NAME': 'Looks a name up in the locals, then in the module, then in the builtins. Each is a dict.',
    'LOAD_SMALL_INT': 'Pushes a small int. CPython keeps these ready-made, so nothing is allocated.',
    'MAKE_FUNCTION': 'Makes a function object from the code object on top of the stack.',
    'POP_ITER': 'Drops the iterator that the loop used.',
    'POP_JUMP_IF_FALSE': 'Jumps when the value is False.',
    'POP_JUMP_IF_TRUE': 'Jumps when the value is True.',
    'POP_TOP': 'Drops the top value: nobody uses the result.',
    'PUSH_EXC_INFO': 'An exception was raised: its handler starts here.',
    'PUSH_NULL': 'Pushes an empty slot where a method call would keep "self".',
    'RAISE_VARARGS': 'Raises an exception.',
    'RESUME': 'The function starts, or goes on after a yield. Python also checks for signals and other threads here.',
    'RETURN_VALUE': 'Ends the function and hands the top value to its caller.',
    'STORE_ATTR': 'Sets an attribute of an object.',
    'STORE_FAST': 'Stores the top value in a local variable.',
    'STORE_GLOBAL': 'Stores the top value under a name of the module.',
    'STORE_NAME': 'Stores the top value under a name, in a dict.',
    'STORE_SUBSCR': 'Runs container[key] = value.',
    'TO_BOOL': 'Turns the value into True or False.',
    'UNPACK_SEQUENCE': 'Splits a sequence into its items.',
    'YIELD_VALUE': 'Hands a value out of the generator and pauses it here.',
}


def explain_op(name: str, family: str | None) -> str:
    text = OPS.get(family or name, '')
    if family:
        text += (
            ' ' if text else ''
        ) + f'{name} is a faster form of {family} that CPython chose after watching this code run.'
    return text
