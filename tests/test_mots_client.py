"""Mots du client : règles et collecte complète avec des réponses simulées, sans réseau ni dépense."""
import argparse
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import mots_client as mc  # noqa: E402
import rapport_theme as rt  # noqa: E402
import run_action  # noqa: E402
from univers_mots_cles import FAILED_A1, DataForSEO, Store  # noqa: E402

THEME = rt.definir_theme("licenciement")


def page(n, titre):
    return {"type": "organic", "url": f"https://site{n}.fr/page-{n}", "domain": f"site{n}.fr", "title": titre}


class FauxApi:
    """Répond comme DataForSEO ; « gâteau au chocolat » mène à des pages hors sujet."""
    def __init__(self):
        self.spent, self.appels = 0.0, []

    def get(self, _):
        return {"result": [{"model_name": m} for m in ("gemini-3.6-flash", "gemini-3.10-flash", "gemini-4-pro", "gemini-9-flash-lite")]}

    def live(self, endpoint, t):
        self.spent += 0.002
        self.appels.append((endpoint, t))
        if endpoint == mc.SERP:
            hors = "chocolat" in t["keyword"]
            items = [page(i + 100 * hors, "Recette" if hors else f"Licenciement abusif : vos droits {i}") for i in range(10)]
            r = [{"items": [*items, {"type": "people_also_ask", "items": [{"title": "Peut-on me virer sans motif ?"}]}]}]
        elif endpoint == mc.LABS:
            r = [{"items": [{"keyword_data": {"keyword": k, "keyword_info": {"search_volume": v}}} for k, v in
                            (("viré sans raison", 90), ("vos droits", 500), ("gâteau au chocolat", 9000), ("licenciement définition", 800))]}]
        elif endpoint == mc.SUGGEST and t["keyword"] == "je suis viré":
            return {"status_code": 40102, "status_message": "No Search Results.", "cost": 0.002, "result": None}
        elif endpoint == mc.SUGGEST:
            r = [{"items": [{"suggestion": "mon patron m'a viré par sms"}]}]
        elif endpoint == mc.ADS:
            r = [{"keyword": k, "search_volume": 140 if k == "viré sans raison" else None} for k in t["keywords"]]
        else:
            r = [{"items": [{"sections": [{"text": '```json\n["mon chef me met dehors", "je suis viré"]\n```'}]}]}]
        return {"status_code": 20000, "cost": 0.002, "result": r}


class Regles(unittest.TestCase):
    def test_registre(self):
        pro = mc.corpus(["Licenciement abusif : indemnités du salarié", "Rupture conventionnelle"])
        self.assertEqual(mc.registre("mon patron m a vire", pro, "fr"), "vecu")
        self.assertEqual(mc.registre("vire sans raison", pro, "fr"), "courant")
        self.assertEqual(mc.registre("indemnite salarie", pro, "fr"), "professionnel")

    def test_reponse_ia_illisible(self):
        self.assertEqual(mc.lire_propositions("désolé"), [])
        self.assertEqual(mc.lire_propositions('voici ["a b", 3, {"x": 1}, "' + "mot " * 30 + '"]'), ["a b"])

    def test_ia_sans_volume_abandonnee_et_equipe_gardee(self):
        c = mc.candidats({"ia": [("mon chef me vire", None)], "equipe": [("on m'a mis dehors", None)], "pages": [("viré par sms", 20)]}, THEME, set(), "fr")
        self.assertEqual([x["norm"] for x in mc.a_verifier(c, 10)], ["on m a mis dehors", "vire par sms"])

    def test_selection_ne_depasse_pas_le_nombre(self):
        c = mc.candidats({"pages": [(f"mon patron abc{chr(97 + i)}", i) for i in range(1, 20)] + [(f"viré xyz{chr(97 + i)}", 100) for i in range(20)]}, THEME, set(), "fr")
        x = mc.a_verifier(c, 10)
        self.assertEqual((len(x), sum(e["registre"] == "vecu" for e in x)), (10, 5))

    def test_estimation(self):
        cmd, _ = run_action.plan("mots_client_estimation", run_action.validate("mots_client_estimation", {"theme": "licenciement"}))
        self.assertIn("--dry-run", cmd[0])
        self.assertLess(mc.estimer(9, 15, 80, True, True)["total"], 0.75)


class Parcours(unittest.TestCase):
    def test_adresses_masquees_par_google(self):
        cachee = {"url": "https://google.com/goto?url=CAES", "breadcrumb": "https://www.cfdt.fr › mes-droits", "title": "J'ai un entretien"}
        claire = {**cachee, "url": "https://www.cfdt.fr/mes-droits/x"}
        self.assertTrue(mc.masquee(cachee["url"]) and not mc.masquee(claire["url"]))
        self.assertEqual((mc.site(cachee), mc.site(claire)), ("cfdt.fr", "cfdt.fr"))
        self.assertEqual(mc.terme_proche([mc.reperes(cachee)], {"a": set(), "b": mc.reperes(claire)}), ("b", 1))

    def test_absence_de_resultat_n_est_pas_un_refus(self):
        self.assertFalse(mc.fatal_status(40102))
        self.assertFalse(mc.fatal_status(40101))
        self.assertTrue(mc.fatal_status(40100) and mc.fatal_status(40200))
        with mock.patch.object(DataForSEO, "_request", side_effect=[{"tasks": [{"status_code": c}]} for c in (40101, 40101, 20000)]), mock.patch("univers_mots_cles.time.sleep"):
            self.assertEqual(DataForSEO("a", "b", 1).live("x", {})["status_code"], 20000)
        self.assertFalse(FAILED_A1.search("40102 No Search Results."))
        self.assertTrue(FAILED_A1.search("40200 Payment Required"))

    def collecte(self, dossier):
        a = argparse.Namespace(lang="fr", termes=None, phrases="mis à la porte", ia=True, pages=3, verifications=20)
        api = FauxApi()
        c = mc.Collecte(api, Store(Path(dossier), "r"), 2250, "fr")
        return mc.collecter(c, THEME, a), c, api

    def test_complet_puis_reprise_sans_repayer(self):
        with tempfile.TemporaryDirectory() as t:
            r, c, api = self.collecte(t)
            mots = {x["norm"]: x for x in r["gardees"]}
            self.assertEqual(set(mots), {"vire sans raison", "mis a la porte", "mon patron m a vire par sms"})
            self.assertEqual((mots["vire sans raison"]["volume"], mots["vire sans raison"]["pages_theme"]), (140, 10))
            self.assertIn(mots["vire sans raison"]["terme_pro"], r["termes"])
            self.assertEqual(r["questions"], [["Peut-on me virer sans motif ?", 3]])
            self.assertEqual(c.erreurs, [])
            ia = next(x for e, x in api.appels if e.endswith("llm_responses/live"))
            self.assertEqual(ia["model_name"], "gemini-3.10-flash")
            self.assertLessEqual(len(ia["user_prompt"]), 500)
            self.assertTrue(ia["user_prompt"].endswith("textes."))
            self.assertEqual(self.collecte(t)[2].appels, [])

    def test_lignes_bigquery(self):
        with tempfile.TemporaryDirectory() as t:
            r, c, _ = self.collecte(t)
            r["collected_at"] = "2026-12-24T10:00:00+00:00"
            a = argparse.Namespace(location=2250, lang="fr")
            with mock.patch.object(Store, "upload", lambda *x: "gs://b/f"), mock.patch.object(mc.bq_utils, "run_sql", return_value=[("mots_client", 3)]) as sql:
                mc.charger(c.store, "licenciement/r", THEME, a, r, 0.5)
            self.assertIn("mots_client_runs", sql.call_args[0][0])

    def test_partie_du_rapport(self):
        e = lambda i, reg, v: {"expression": f"x{i}", "registre": reg, "volume": v, "terme_pro": "licenciement abusif", "pages_theme": 5, "pages_vues": 10, "contient_theme": False}  # noqa: E731
        d = rt.client({"jour": "2026-12-24", "pages": 3, "candidates": 50, "verifiees": 40, "questions": [], "expressions": [e(i, "courant", 1000 - i) for i in range(30)] + [e(99, "vecu", None)]})
        self.assertEqual((len(d["expressions"]), d["gardees"], d["vecu"]), (14, 31, 1))
        self.assertIn("x99", [x["expression"] for x in d["expressions"]])
        self.assertIsNone(rt.client(None))


if __name__ == "__main__":
    unittest.main()
