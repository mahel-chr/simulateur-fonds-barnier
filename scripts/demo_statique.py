"""Construit web/demo.html : la page avec des résultats réels précalculés (pour un partage sans serveur)."""
import json
import sys
from pathlib import Path

racine = Path(__file__).resolve().parent.parent
donnees = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
page = (racine / "web" / "index.html").read_text(encoding="utf-8")
js = json.dumps(donnees, ensure_ascii=False, default=str).replace("</", "<\\/")
(racine / "web" / "demo.html").write_text(page.replace("/*DONNEES*/[]", js), encoding="utf-8")
print(racine / "web" / "demo.html")
