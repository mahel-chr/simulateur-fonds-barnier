import json, sys
from pathlib import Path
from barnier.national import recenser
s = recenser(Path(sys.argv[1]), Path("fiches"))
print(json.dumps(s, ensure_ascii=False, indent=1))
