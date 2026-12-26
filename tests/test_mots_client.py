"""Mots des internautes : règles et collecte complète avec des réponses simulées, sans réseau ni dépense."""
import argparse
import sys
import json
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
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

    def live(self, endpoint, t, prevu=0.0):
        self.spent += 0.002
        self.appels.append((endpoint, t))
        if endpoint == mc.SERP:
            hors = "chocolat" in t["keyword"]
            items = [page(i + 100 * hors, "Recette" if hors else f"Licenciement abusif : vos droits {i}") for i in range(10)]
            r = [{"items": [*items, {"type": "people_also_ask", "items": [{"title": "Peut-on me virer sans motif ?"}]}]}]
        elif endpoint == mc.LABS:
            r = [{"items": [{"keyword_data": {"keyword": k, "keyword_info": {"search_volume": v}}, "ranked_serp_element": {"serp_item": {"rank_group": 4}}} for k, v in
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
        for texte, attendu in (("mon patron m a dit", "vecu"), ("vire sans raison", "familier"), ("touche t on le chomage pour faute grave", "familier"),
                               ("peut on reprendre le travail apres une inaptitude", "question"), ("quelle indemnite", None), ("rupture conventionnelle cesu", None)):
            self.assertEqual(mc.registre(texte, "fr"), attendu, texte)
        self.assertEqual((mc.registre("my boss fired me", "en"), mc.registre("how to dismiss employee", "en")), ("vecu", "question"))

    def test_variantes_reunies(self):
        x = lambda e, v: {"expression": e, "norm": e, "volume": v}  # noqa: E731
        self.assertEqual([y["expression"] for y in mc.sans_variantes([x("se faire virer", 90), x("comment se faire virer", 140), x("viree pour faute grave", 70), x("vire pour faute grave", 70)])],
                         ["comment se faire virer", "vire pour faute grave"])

    def test_reponse_ia_illisible(self):
        self.assertEqual(mc.lire_propositions("désolé"), [])
        self.assertEqual(mc.lire_propositions('voici ["a b", 3, {"x": 1}, "' + "mot " * 30 + '"]'), ["a b"])

    def test_ia_sans_volume_abandonnee_et_equipe_gardee(self):
        c = mc.candidats({"ia": [{"texte": "mon chef me vire"}], "equipe": [{"texte": "indemnité négociée"}], "suggestions": [{"texte": "viré par sms", "volume": 20}],
                          "pages": [{"texte": "comment se faire virer", "volume": 140, "page": "https://a.fr/b", "rang": 4, "terme": "t"}, {"texte": "faute grave", "volume": 9, "page": "u", "rang": 1, "terme": "t"}]}, THEME, "fr")
        self.assertEqual([x["norm"] for x in mc.a_verifier(c, 10)], ["indemnite negociee", "vire par sms"])
        self.assertEqual(c["comment se faire virer"]["page_rang"], 4)
        self.assertNotIn("faute grave", c)

    def test_questions_du_rapport_reparties_par_terme(self):
        import rapport_theme as rt
        e = lambda i, t: {"expression": f"q{i:02d}", "registre": "question", "volume": 900 - i, "terme_pro": t, "contient_theme": False}  # noqa: E731
        x = [e(i, "a") for i in range(20)] + [e(30, "b"), e(31, "c")]
        r = rt.client({"jour": "2026-12-24", "pages": 1, "candidates": 1, "verifiees": 1, "expressions": x})
        self.assertEqual((len(r["expressions"]), {y["terme_pro"] for y in r["expressions"]}), (16, {"a", "b", "c"}))

    def test_vocabulaire_internaute(self):
        """« Client » est banni des textes affichés : on écrit « internaute », avec le pays et le thème."""
        racine = Path(run_action.__file__).parent
        for f in ("console/actions.json", "console/public/guide.html", "console/public/guide.js", "console/public/economie.js", "console/public/opportunites.js", "console/public/radar.js", "console/lib/radar.js", "console/lib/sites.js", "console/lib/offres.js", "rapports/modele.js", "rapports/secteurs.json", "rapports/contenus/licenciement.js"):
            texte = re.sub(r"g-mots-client|mots_client\w*|client_no|//.*", "", (racine / f).read_text(encoding="utf-8"))
            self.assertIsNone(re.search(r"\bclient", texte, re.I), f)

    @unittest.skipUnless(shutil.which("node") and (Path(run_action.__file__).parent / "rapports/node_modules").exists(), "Node absent")
    def test_partie_internautes_du_rapport(self):
        import rapport_theme as rt
        from tests import test_rapport
        e = {"expression": "mon boss me vire", "registre": "vecu", "volume": 10, "terme_pro": None, "pages_theme": 9, "pages_vues": 10, "page_url": None, "page_rang": None, "contient_theme": False}
        lignes = {**test_rapport.lignes(), "client": {"jour": "2026-12-24", "pages": 1, "candidates": 2, "verifiees": 1, "questions": [], "expressions": [e]}}
        lignes["mots"] = [test_rapport.mot(f"licenciement {w}", [900 + 31 * i, 880 + 29 * i, 700 + 23 * i, 500 + 17 * i]) for i, w in enumerate(
            ("abusif", "economique", "faute grave", "inaptitude", "indemnite", "preavis", "chomage", "csp", "lettre", "calcul", "prudhommes", "definition"))]
        d = {**rt.calculer(rt.definir_theme("licenciement"), lignes), "genere_le": "2026-12-24"}
        code = "const r=require('./rapports/rapport.js');process.stdout.write(JSON.stringify(r.construire(JSON.parse(require('fs').readFileSync(0,'utf8')),require('./rapports/contenus/licenciement.js')).contenu))"
        r = subprocess.run(["node", "-e", code], input=json.dumps(d), capture_output=True, text=True, cwd=Path(run_action.__file__).parent)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertIn("Les mots des internautes en France sur le licenciement", r.stdout)
        self.assertIsNone(re.search(r"\bclients?\b", r.stdout, re.I))
        for attendu in ("Les enseignements à retenir", "Les enseignements généraux", "Un enseignement par sous-thème", "**Côté droit :**"):
            self.assertIn(attendu, r.stdout)
        self.assertEqual(r.stdout.count("Première question des internautes, "), 1)
        # Le rapport éclaire l'évolution des recherches : aucun conseil pour attirer une clientèle.
        for interdit in ("Plan d’action", "Décisions à prendre", "offre de conseil", "Publier", "page de référence", "prix du clic", "campagne"):
            self.assertNotIn(interdit.lower(), r.stdout.lower())
        # Le résumé de la page 2 et la partie détaillée portent les mêmes leçons.
        contenu = json.loads(r.stdout)
        bref = next(b["ol"] for b in contenu["bref"] if "ol" in b)
        detail = next(b["ol"] for b in contenu["blocks"] if isinstance(b, dict) and b.get("n") == 3)
        self.assertTrue(bref and bref == detail[:5])
        # Chaque enseignement rédigé correspond à un sous-thème commenté en droit.
        cles = subprocess.run(["node", "-p", "const c=require('./rapports/contenus/licenciement.js');JSON.stringify([Object.keys(c.fiches),Object.keys(c.enseignements)])"],
                              capture_output=True, text=True, cwd=Path(run_action.__file__).parent)
        fiches, enseignements = json.loads(cles.stdout)
        self.assertEqual(sorted(fiches), sorted(enseignements))

    def test_estimation(self):
        cmd, _ = run_action.plan("mots_client_estimation", run_action.validate("mots_client_estimation", {"theme": "licenciement"}))
        self.assertIn("--dry-run", cmd[0])
        self.assertLess(mc.estimer(9, 10, 40, True, True)["total"], 0.9)


class Parcours(unittest.TestCase):
    def test_appels_simultanes_sous_le_plafond(self):
        api = DataForSEO("a", "b", 0.01)

        def reponse(*_):
            time.sleep(0.05)
            api.spent += 0.004
            return {"tasks": [{"status_code": 20000}]}

        def un(_):
            try:
                return bool(api.live("x", {}, 0.004))
            except mc.BudgetExceeded:
                return False
        with mock.patch.object(api, "_request", reponse), ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(un, range(8))), 2)
        self.assertLessEqual(api.spent, 0.01)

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
            self.assertEqual((mots["vire sans raison"]["volume"], mots["vire sans raison"]["page_rang"]), (90, 4))
            self.assertIn(mots["vire sans raison"]["terme_pro"], r["termes"])
            self.assertEqual(r["questions"], [["Peut-on me virer sans motif ?", 2]])
            self.assertEqual(c.erreurs, [])
            ia = next(x for e, x in api.appels if e.endswith("llm_responses/live"))
            self.assertEqual(ia["model_name"], "gemini-3.10-flash")
            self.assertLessEqual(len(ia["user_prompt"]), 500)
            self.assertTrue(ia["user_prompt"].endswith("textes."))
            self.assertEqual(self.collecte(t)[2].appels, [])

    def test_plafond_atteint_pendant_la_preuve(self):
        with tempfile.TemporaryDirectory() as t:
            vrai = FauxApi.live

            def live(api, endpoint, x, prevu=0.0):
                if endpoint == mc.SERP and x.get("keyword") == "mis à la porte":
                    raise mc.BudgetExceeded("plafond")
                return vrai(api, endpoint, x)
            with mock.patch.object(FauxApi, "live", live):
                r, c, _ = self.collecte(t)
            self.assertIn("vire sans raison", {x["norm"] for x in r["gardees"]})
            self.assertIn("plafond atteint : 1 vérification", c.erreurs[-1])

    def test_lignes_bigquery(self):
        with tempfile.TemporaryDirectory() as t:
            r, c, _ = self.collecte(t)
            r["collected_at"] = "2026-12-24T10:00:00+00:00"
            a = argparse.Namespace(location=2250, lang="fr")
            with mock.patch.object(Store, "upload", lambda *x: "gs://b/f"), mock.patch.object(mc.bq_utils, "run_sql", return_value=[("mots_client", 3)]) as sql:
                mc.charger(c.store, "licenciement/r", THEME, a, r, 0.5)
            self.assertIn("mots_client_runs", sql.call_args[0][0])

    def test_partie_du_rapport(self):
        e = lambda i, reg, v: {"expression": f"x{i}", "registre": reg, "volume": v, "terme_pro": "licenciement abusif", "pages_theme": 5, "pages_vues": 10, "page_url": None, "page_rang": None, "contient_theme": False}  # noqa: E731
        d = rt.client({"jour": "2026-12-24", "pages": 3, "candidates": 50, "verifiees": 40, "questions": [], "expressions": [e(i, "question", 1000 - i) for i in range(30)] + [e(99, "vecu", None)]})
        self.assertEqual((len(d["expressions"]), d["gardees"], d["vecu"]), (16, 31, 1))
        self.assertIn("x99", [x["expression"] for x in d["expressions"]])
        self.assertIsNone(rt.client(None))


if __name__ == "__main__":
    unittest.main()
