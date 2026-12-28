import json, sys
from pathlib import Path
from barnier import moisson
sv = json.load(open(sys.argv[1]))
print(json.dumps(moisson.moissonner(Path(sys.argv[2]), Path(sys.argv[3]), sv, travailleurs=3, pas=int(sys.argv[4]) if len(sys.argv) > 4 else 5000), ensure_ascii=False))
