"""Recense les pièces PDF publiées sur Géorisques pour chaque PPRN de GASPAR (journal JSONL, reprise possible)."""
import csv, json, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from barnier.documents_georisques import documents

plans = [r["id_gaspar"] for r in csv.DictReader(open(sys.argv[1], encoding="utf-8"), delimiter=";")]
journal = Path(sys.argv[2])
deja = {json.loads(l)["id_gaspar"] for l in open(journal)} if journal.exists() else set()
def un(i):
    try:
        return {"id_gaspar": i, "documents": documents(i)}
    except Exception as e:
        return {"id_gaspar": i, "erreur": str(e)[:150]}
with open(journal, "a") as out, ThreadPoolExecutor(8) as ex:
    for k, r in enumerate(ex.map(un, [p for p in plans if p not in deja])):
        if "erreur" in r:
            continue
        out.write(json.dumps(r, ensure_ascii=False) + "\n"); out.flush()
        if k % 500 == 0:
            print(k, flush=True)
