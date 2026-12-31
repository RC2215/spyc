import json
data = list(range(100000))
total = sum(data)
text = json.dumps(data)
words = sorted(text.split(', '))
squares = [n * n for n in data]
print(total, len(words))
