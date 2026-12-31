def parse(text):
    return int(text)


for text in ['1', 'two', '3']:
    try:
        value = parse(text)
    except ValueError as error:
        print('bad:', error)
    else:
        print(value)
