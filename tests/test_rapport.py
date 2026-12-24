"""Calculs des rapports, sans réseau. La fabrication complète est testée si Node et LibreOffice sont présents."""
import json
import subprocess
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import rapport_theme as rt  # noqa: E402
import run_action  # noqa: E402

FIN = "2026-10"


def mot(texte, niveaux, cpc=1.0):
    """niveaux : volume mensuel de chaque année, de la plus ancienne à la plus récente."""
    n = len(niveaux) * 12
    serie = " ".join(f"{rt.decaler(FIN, i - n + 1)}:{niveaux[i // 12] + i % 12}" for i in range(n))
    return {"keyword": texte, "keyword_norm": rt.normalize(texte), "cpc": cpc, "serie": serie}


def lignes(extra=()):
    mots = [mot(f"divorce sujet{i}", [1000 + 13 * i, 1000 + 13 * i, 800 + 13 * i, 400 + 7 * i]) for i in range(12)]
    return {"collecte": {"run_id": "r", "jour": "2026-12-07", "n": 12}, "mots": [*mots, *extra], "territoires": []}


class Calculs(unittest.TestCase):
    def calc(self, extra=(), **kw):
        return rt.calculer(rt.definir_theme("Le divorce"), {**lignes(extra), **kw})

    def test_theme(self):
        self.assertEqual(rt.definir_theme("Le licenciement")["mots"], ["licenci"])
        self.assertEqual(rt.definir_theme("licenciement")["cle"], "licenciement")
        t = rt.definir_theme("Congés payés", "congé payé ; CONGES")
        self.assertEqual((t["cle"], t["mots"]), ("conges-payes", ["conge paye", "conges"]))
        for mauvais in ("ab", "!!!"):
            with self.assertRaises(rt.Arret):
                rt.definir_theme(mauvais)

    def test_motif_en_debut_de_mot(self):
        m = rt.motif(["bail"])
        self.assertTrue(re.search(m, "le bailleur"))
        self.assertFalse(re.search(m, "travail"))
        self.assertTrue(re.search(rt.motif(["a.b"]), "a.b"))
        self.assertFalse(re.search(rt.motif(["a.b"]), "axb"))

    def test_total_egal_a_la_somme_des_sous_themes(self):
        d = self.calc()
        self.assertAlmostEqual(sum(x["mois"] for x in d["sous_themes"]), d["ensemble"]["mois"])
        self.assertAlmostEqual(sum(x["part"] for x in d["sous_themes"]), 100)
        self.assertEqual(sum(x["n"] for x in d["sous_themes"]), d["comparables"])
        self.assertLess(d["annees"][-1]["evolution"], -40)

    def test_variantes_comptees_une_fois(self):
        a = mot("divorce amiable", [500] * 4)
        d = self.calc([a, {**a, "keyword": "divorces amiables", "keyword_norm": "divorces amiables"}])
        self.assertEqual((d["formulations"], d["uniques"]), (14, 13))

    def test_volume_anormal_ecarte_et_signale(self):
        d = self.calc([mot("divorce", [2000, 2000, 2000, 50000])])
        self.assertEqual([e["mot"] for e in d["ecartes"]], ["divorce"])
        self.assertEqual(d["ensemble"]["mois"], self.calc()["ensemble"]["mois"])

    def test_rupture_de_serie_non_comparee(self):
        l = lignes()
        for m in l["mots"]:
            m["serie"] = " ".join(f"{a}:{int(b) * (1 if a < '2024-03' else 3)}" for a, b in (x.split(":") for x in m["serie"].split()))
        d = rt.calculer(rt.definir_theme("divorce"), l)
        self.assertEqual(d["rupture"], "2024-03")
        self.assertEqual([a["note"] for a in d["annees"]], ["Première année", "Non comparable", "Non comparable", None])

    def test_trop_peu_de_donnees(self):
        l = lignes()
        l["mots"] = l["mots"][:5]
        with self.assertRaisesRegex(rt.Arret, "seulement 5"):
            rt.calculer(rt.definir_theme("divorce"), l)

    def test_information_et_conseil(self):
        l = lignes([mot("divorce avocat", [10, 10, 10, 90]), mot("modele lettre divorce", [500] * 4), mot("salaire avocat divorce", [300] * 4)])
        t = {**rt.definir_theme("divorce"), "branche": "droit de la famille"}
        c = rt.calculer(t, l)["conseil"]
        self.assertEqual({k: v["n"] for k, v in c["types"].items()}, {"information": 13, "outil": 1, "conseil": 1})
        self.assertAlmostEqual(sum(x["part"] for x in c["types"].values()), 100)
        self.assertIsNone(c["branche"])
        pic = mot("avocat famille", [1000] * 4)
        mois = pic["serie"].split()
        mois[-7] = mois[-7].split(":")[0] + ":40000"
        l.update(villes=["Tribunal judiciaire d'Angoulême", "Lyon"], conseil=[{**pic, "serie": " ".join(mois)}, mot("avocat famille lyon", [200] * 4),
                 mot("avocat famille angouleme", [150] * 4), mot("avocat famille gratuit", [120] * 4), mot("salaire avocat famille", [900] * 4)])
        d = rt.calculer(t, l)
        b = d["conseil"]["branche"]
        self.assertEqual({k: v["n"] for k, v in b["groupes"].items()}, {"general": 1, "ville": 2, "gratuit": 1, "prix": 0})
        self.assertEqual((len(b["pics"]), b["pics"][0]["volume"]), (1, 40000))
        self.assertLess(abs(b["evolution"]), 2)  # le pic isolé ne fait pas la tendance
        self.assertEqual(d["ensemble"]["mois"], sum(x["mois"] for x in d["conseil"]["types"].values()))  # la branche ne s'ajoute pas

    def test_recherches_precises_et_mot_seul(self):
        d = self.calc([mot("divorce", [2000, 2000, 2000, 9000]), mot("les divorces", [300] * 4)])
        self.assertEqual((d["precises"]["n"], d["seul"]["mot"], d["seul"]["ecarte"]), (12, "divorce", True))
        self.assertLess(d["precises"]["evolution"], -40)  # le mot seul n'entre pas dans les recherches précises
        self.assertAlmostEqual(d["precises"]["total"], 12 * self.calc()["ensemble"]["mois"])

    def test_titre_de_couverture(self):
        cas = [["Le licenciement", 1907390, 2863060, -33.4], ["Les congés payés", 500000, 400000, 25], ["L’astreinte", 1200000, 1190000, 1], ["Le bail", 30000, 10000, 200], ["Le vol", 83, 100, -17]]
        js = "const {titre}=require('./rapports/rapport.js');console.log(JSON.stringify(" + json.dumps(cas) + ".map(([a,t,p,e])=>titre(a,{total:t,avant:p,evolution:e}))))"
        r = json.loads(subprocess.run(["node", "-e", js], cwd=Path(__file__).parents[1], capture_output=True, text=True, check=True).stdout)
        r = [x.replace("\u202f", " ").replace("\u00a0", " ") for x in r]
        self.assertEqual(r[0], "Licenciement : 1 recherche précise sur 3 a disparu en un an")
        self.assertEqual(r[1], "Congés payés : +25 % de recherches précises en un an")
        self.assertEqual(r[2], "Astreinte : 1,2 million de recherches précises en un an")
        self.assertEqual(r[3], "Bail : 3,0 fois plus de recherches précises en un an")
        self.assertEqual(r[4], "Vol : −17 % de recherches précises en un an")

    def test_nom_du_rapport(self):
        for nom in ("Droit", "Santé", "Tourisme", "Énergie"):
            self.assertTrue(rt.definir_secteur(nom)["demande"].startswith("d’information"))

    def test_extrait_sans_balisage(self):
        t = "Le ` [Début de la mise en surbrillance] **divorce** [Fin de la mise en surbrillance] ` est [prévu](https://a.fr).[[1]](https://b.fr)"
        self.assertEqual(rt.extrait(t), "Le divorce est prévu.")

    @unittest.skipUnless(shutil.which("soffice") and shutil.which("node") and (rt.DOSSIER / "node_modules").exists(), "Node ou LibreOffice absent")
    def test_fabrication_complete(self):
        d = {**self.calc(), "genere_le": "2026-12-23"}
        with tempfile.TemporaryDirectory() as t:
            r = rt.fabriquer(d, Path(t), "Vantedge-Rapport-divorce")
            self.assertFalse(r["droit"])
            xml = zipfile.ZipFile(Path(t) / r["fichiers"][0]).read("word/document.xml").decode()
            self.assertGreater((Path(t) / r["fichiers"][1]).stat().st_size, 50000)
        self.assertFalse(re.search(r"undefined|NaN|\*\*|__", re.sub(r"<[^>]+>", " ", xml)))
        ids = re.findall(r'<w:bookmarkStart[^>]*w:id="(\d+)"', xml)
        self.assertEqual(len(ids), len(set(ids)))


class Console(unittest.TestCase):
    def test_action(self):
        p = run_action.validate("rapport", {"theme": "Accident du travail"})
        cmds, ctx = run_action.plan("rapport", p)
        self.assertIn("--theme=Accident du travail", cmds[0])
        self.assertIn("/rapports/accident-du-travail/", ctx["gcs"])
        self.assertIn("--modele", run_action.plan("rapport_modele", run_action.validate("rapport_modele", {}))[0][0])
        for mauvais in ("a", "<b>titre</b>", "[lien](x)"):
            with self.assertRaises(run_action.InvalidParams):
                run_action.validate("rapport", {"theme": mauvais})


if __name__ == "__main__":
    unittest.main()
