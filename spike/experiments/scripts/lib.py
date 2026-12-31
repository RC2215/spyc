import json
import statistics

data = list(range(2000))
mean = statistics.mean(data)
text = json.dumps(data)
print(mean, len(text))
