"""Onglet « Opportunités » : tri des mots-clés, calculs et stratégie Google Ads."""
import json
import subprocess
import unittest
from pathlib import Path

CONSOLE = Path(__file__).resolve().parent.parent / "console"


def node(code):
    r = subprocess.run(["node", "--input-type=module", "-e", f"""
import vm from "node:vm"; import fs from "node:fs";
const M = await import({json.dumps((CONSOLE / 'lib/opportunites.js').as_uri())});
const c = {{ module: {{ exports: {{}} }}, Intl }};
vm.runInNewContext(fs.readFileSync({json.dumps(str(CONSOLE / 'public/economie.js'))}, "utf8"), c);
const E = c.module.exports;
const mot = (keyword, volume, plus = {{}}) => ({{ secteur: "Droit", location_code: 2250, keyword, volume, cpc: 1, concurrence: 10, intent: "informationnel",
  enchere_basse: 0.5, enchere_haute: 2, serie: null, theme: null, ...plus }});
const sortie = await (async () => {{ {code} }})();
console.log(JSON.stringify(sortie));"""], capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


class Tri(unittest.TestCase):
    def test_chaque_mot_dans_la_bonne_offre(self):
        cas = {
            "avocate licenciement paris": "professionnel", "lettre de licenciement": "document", "calcul indemnité licenciement": "simulateur",
            "formation licenciement rh": "formation", "logiciel licenciement": "logiciel", "licenciement prix": "prestation",
            "procédure de licenciement": "demarche", "licenciement avocat gratuit": "gratuit", "licenciement définition": "definition",
            "licenciement france travail": "marque", "licenciement": "info",
        }
        vu = node(f"return Object.fromEntries({json.dumps(list(cas))}.map((k) => {{ const r = M.classer(mot(k, 100), 'Licenciement'); return [k, r.offre || r.exclu || 'info']; }}));")
        self.assertEqual(vu, cas)

    def test_les_mots_du_theme_ne_font_pas_une_offre(self):
        vu = node("return [M.classer(mot('courrier picard', 9), 'Courrier'), M.classer(mot('modèle de courrier', 9), 'Courrier'), M.classer(mot('courrier recommandé', 9, { concurrence: 66 }), 'Courrier')];")
        self.assertEqual(vu, [{"info": True}, {"offre": "document"}, {"offre": "large"}])

    def test_les_variantes_ne_comptent_qu_une_fois(self):
        vu = node("""const d = M.opportunites([mot("avocat en droit du travail", 8100), mot("avocats droit du travail", 8100), mot("avocat droit du travail lyon", 1300),
          mot("lettre démission", 500, { serie: "2026-01:5 2026-02:7" }), mot("courrier pour démissionner", 500, { serie: "2026-01:5 2026-02:7" })]);
          return d.opportunites.map((o) => [o.theme, o.offre, o.volume, o.nb, o.mots[0].variantes, o.mois]);""")
        self.assertEqual(vu, [["Droit du travail", "professionnel", 9400, 2, 2, []],
                              ["Démission", "document", 500, 1, 2, [{"ym": "2026-01", "volume": 5}, {"ym": "2026-02", "volume": 7}]]])

    def test_autre_secteur_sans_themes_du_droit(self):
        vu = node("return M.opportunites([mot('devis licenciement', 500, { secteur: 'Commerce' }), mot('étude de marché prix', 90, { secteur: 'Commerce', theme: 'Etude de marché' })]).opportunites.map((o) => o.id);")
        self.assertEqual(vu, ["Commerce|2250|etude de marche|prestation"])


class Economie(unittest.TestCase):
    O = "const o = { id: 'x', theme: 'Démission', offre: 'document', volume: 10000, cpc: 1, mots: [{ keyword: 'lettre de démission' }], mois: [] };"

    def test_calcul(self):
        r = node(self.O + "return E.calculer(o, { change: 0.9, part: 50, ctr: 10, prix: 100, marge: 50, achats: 2, contact: 10, vente: 20 });")
        # 10 000 × 50 % × 10 % = 500 clics ; 2 % finissent en vente ; clic à 0,90 € -> 45 € par vente ; valeur 100 € par acheteur.
        for cle, attendu in {"clics": 500, "contacts": 50, "ventes": 10, "budget": 450, "cac": 45, "ltv": 100, "ratio": 100 / 45,
                             "resultat": 550, "clicMax": 2, "coutContact": 9, "roas": 2000 / 450}.items():
            self.assertAlmostEqual(r[cle], attendu, places=6, msg=cle)

    def test_encheres_et_clics_de_test(self):
        r = node("return [E.encheres({ contacts: 29 })[0], E.encheres({ contacts: 30 })[0], E.clicsDeTest({ contact: 3 }), E.verdict(3, 0.5)[1], E.verdict(3, 2)[0], E.verdict(0.9)[0]];")
        self.assertIn("Maximiser les clics", r[0])
        self.assertIn("CPA cible", r[1])
        self.assertEqual(r[2:], [100, "Rentable mais trop rare", "success", "failure"])

    def test_chaque_offre_a_ses_textes_et_ses_reglages(self):
        r = node("""const theme = "Barème des indemnités de licenciement sans cause réelle et sérieuse";
          return [...M.OFFRES.map((x) => x.id), "large"].flatMap((offre) => ["Démission", theme].map((t) => { const o = { theme: t, offre, volume: 900, cpc: 2, mots: [{ keyword: t.toLowerCase() }] };
            const h = { ...E.HYP_COMMUNES, ...E.OFFRES_VENTE[offre].hyp }; return [E.annonces(o), E.reglages(o, h, "France"), E.hypotheses(o, h)]; }));""")
        self.assertEqual(len(r), 16)
        for annonces, reglages, hypotheses in r:
            self.assertGreaterEqual(len(annonces["titres"]), 3)
            self.assertTrue(all(len(t) <= 30 for t in annonces["titres"]), annonces)
            self.assertTrue(annonces["descriptions"] and all(len(t) <= 90 for t in annonces["descriptions"]), annonces)
            self.assertGreater(sum(len(l) for _, l in reglages), 40)
            texte = json.dumps([reglages, hypotheses], ensure_ascii=False)
            self.assertNotRegex(texte, r"NaN|undefined|Infinity|null")


if __name__ == "__main__":
    unittest.main()
