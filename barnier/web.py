"""Site de démonstration : API JSON + page web.  uvicorn barnier.web:app"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from .pipeline import eligibilite

app = FastAPI(title="Éligibilité fonds Barnier (ETPPRN)")
PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"


@app.get("/")
def page():
    return FileResponse(PAGE)


@app.get("/api/sante")
def sante():
    return {"ok": True}


@app.get("/api/eligibilite")
def api_eligibilite(adresse: str, usage: Literal["habitation", "mixte", "professionnel"] = "habitation",
                    salaries: Optional[int] = None, construit: Optional[date] = None,
                    catnat: Optional[bool] = None, valeur_venale: Optional[float] = None,
                    cout_travaux: Optional[float] = None):
    r = eligibilite(adresse, usage, salaries, construit, catnat, valeur_venale, cout_travaux)
    if "erreur" in r:
        raise HTTPException(404, r["erreur"])
    return r
