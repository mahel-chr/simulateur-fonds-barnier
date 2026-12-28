// node tests/js/regles.test.mjs : le moteur du site répond comme le paquet Python sur tous les scénarios.
import fs from "fs";
import * as M from "../../site/moteur.js";
const bareme = JSON.parse(fs.readFileSync(new URL("../../site/donnees/bareme.json", import.meta.url)));
const S = JSON.parse(fs.readFileSync(new URL("./scenarios.json", import.meta.url)));
let ko = 0;
for (const s of S) {
  const r = M.evaluer(bareme, s.bien, [s.zone], s.papis);
  const obtenu = { mesure: r.mesure, verdict: r.verdict, confiance: r.confiance, aide_estimee: r.aide_estimee, raisons: r.raisons_confiance };
  if (JSON.stringify(obtenu) !== JSON.stringify(s.attendu)) { if (ko++ < 5) console.log("ÉCART", JSON.stringify(s.attendu), JSON.stringify(obtenu)); }
}
console.log(`${S.length - ko}/${S.length} scénarios identiques`);
process.exit(ko ? 1 : 0);
