"""Relevés de visibilité : passage complet contre une fausse API DataForSEO, sans réseau ni dépense."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import releves_visibilite as rv  # noqa: E402
import releves_visibilite_bq as bq  # noqa: E402
from bq_utils import check_columns  # noqa: E402
from univers_mots_cles import Store  # noqa: E402

REFS = [{"domain": "www.service-public.fr", "url": "https://www.service-public.fr/a", "title": "A"},
        {"domain": "cabinet-avocat.fr", "url": "https://cabinet-avocat.fr/b", "title": "B"}]
GOOGLE = [
    {"type": "ai_overview", "markdown": None, "references": None, "items": [
        {"type": "ai_overview_element", "title": "Titre", "text": "Texte", "references": REFS},
        {"type": "ai_overview_element", "text": "Suite", "references": REFS[:1]}]},
    {"type": "organic", "rank_group": 1, "rank_absolute": 2, "domain": "www.Exemple.fr", "url": "https://x", "title": "X"},
    {"type": "local_pack", "rank_group": 1, "rank_absolute": 3, "domain": None, "url": None, "title": "Cabinet"},
    {"type": "people_also_ask", "rank_group": 1, "rank_absolute": 4, "items": [
        {"title": "Question ?", "expanded_element": [{"url": "https://www.site.fr/p", "domain": "www.site.fr", "title": "T"}]},
        {"title": "Autre ?", "expanded_element": None}]},
    {"type": "related_searches", "items": ["a"]}]


class FakeApi(BaseHTTPRequestHandler):
    tasks: dict = {}
    posted: list = []
    seen: set = set()
    fail: set = set()  # mots-clés dont la tâche échoue

    def reply(self, tasks, cost=0.0):
        body = json.dumps({"status_code": 20000, "cost": cost, "tasks": tasks}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        out = []
        for t in json.loads(self.rfile.read(int(self.headers["Content-Length"]))):
            tid = f"id{len(self.posted)}"
            self.posted.append((self.path, t))
            self.tasks[tid] = (self.path, t)
            out.append({"id": tid, "status_code": 20100, "cost": 0.001})
        self.reply(out, 0.001 * len(out))

    def do_GET(self):
        tid = self.path.rsplit("/", 1)[1]
        path, t = self.tasks[tid]
        if tid not in self.seen:  # première interrogation : tâche pas encore prête
            self.seen.add(tid)
            return self.reply([{"id": tid, "status_code": 20100, "status_message": "Task Created."}])
        task = {"id": tid, "status_code": 20000, "cost": 0.001}
        if t["keyword"] in self.fail:
            task.update(status_code=40103, status_message="Task execution failed")
        else:
            items = GOOGLE if "organic" in path else [{"type": "ai_overview", "markdown": "Réponse", "references": REFS}]
            if t.get("device") == "mobile":
                items = GOOGLE[1:]
            task["result"] = [{"datetime": "2026-12-23 10:00:00 +00:00", "items": items}]
        self.reply([task])

    def log_message(self, *a):
        pass


class Passage(unittest.TestCase):
    def setUp(self):
        FakeApi.tasks, FakeApi.posted, FakeApi.seen, FakeApi.fail = {}, [], set(), set()
        self.srv = HTTPServer(("127.0.0.1", 0), FakeApi)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def collect(self, *args):
        # Attente de la file ramenée à zéro.
        code = "import sys,time; time.sleep=lambda s: None; import releves_visibilite as r; sys.argv[0]='x'; r.main()"
        env = {**os.environ, "DATAFORSEO_API": f"http://127.0.0.1:{self.srv.server_port}", "NO_PROXY": "127.0.0.1",
               "no_proxy": "127.0.0.1", "DATAFORSEO_LOGIN": "test", "DATAFORSEO_PASSWORD": "test"}
        return subprocess.run([sys.executable, "-c", code, "--etude", "essai", "--no-gcs", "--out", str(self.out), *args],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)

    CREATE = ("--location", "1006410", "--requetes", "licenciement abusif; Licenciement  abusif ;viré sans motif | Licenciement")

    def test_passage_complet_puis_second(self):
        r = self.collect(*self.CREATE, "--nouveau-passage", "20261223-100000", "--phase", "avant")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(FakeApi.posted), 6)  # 2 recherches × 2 appareils + 2 Mode IA
        google = [t for p, t in FakeApi.posted if "organic" in p]
        self.assertTrue(all(t["load_async_ai_overview"] and t["location_code"] == 1006410 for t in google))

        store = Store(self.out / "essai", "20261223-100000")
        etude = json.loads((self.out / "essai" / "etude.json").read_text())
        self.assertEqual([(r["texte"], r["theme"]) for r in etude["requetes"]],
                         [("licenciement abusif", None), ("viré sans motif", "Licenciement")])
        rows = bq.passage_rows(store, etude, store.read("manifest.json"))
        check_columns(bq.TABLES_RELEVE, rows)
        check_columns(bq.TABLES_ETUDE, bq.etude_rows(etude))
        self.assertEqual(len(rows["releves"]), 6)
        self.assertEqual(sum(x["ia_presente"] for x in rows["releves"]), 4)
        self.assertEqual({x["phase"] for x in rows["releves"]}, {"avant"})
        self.assertEqual(len(rows["sources_ia"]), 8)
        self.assertEqual(rows["releves"][0]["releve_le"], "2026-12-23 10:00:00.000000+00:00")

        r = self.collect("--nouveau-passage", "20261224-100000")  # l'étude suffit
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(FakeApi.posted), 12)
        self.assertTrue((self.out / "essai" / "20261223-100000" / "manifest.json").exists())

    def test_reprise_ne_refait_que_les_erreurs(self):
        FakeApi.fail = {"viré sans motif"}
        r = self.collect(*self.CREATE, "--nouveau-passage", "20261223-100000")
        self.assertEqual(r.returncode, 0, r.stderr)
        store = Store(self.out / "essai", "20261223-100000")
        self.assertEqual(store.read("manifest.json")["releves_en_erreur"], 3)
        etude = json.loads((self.out / "essai" / "etude.json").read_text())
        ko = [x for x in bq.passage_rows(store, etude, store.read("manifest.json"))["releves"] if not x["valable"]]
        self.assertEqual([x["ia_presente"] for x in ko], [None] * 3)
        FakeApi.fail = set()
        r = self.collect("--passage", "20261223-100000")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(FakeApi.posted), 9)
        self.assertEqual(store.read("manifest.json")["releves_en_erreur"], 0)

    def test_rien_n_est_paye_au_dela_du_plafond_ni_en_estimation(self):
        self.assertEqual(self.collect(*self.CREATE, "--max-cost", "0.001").returncode, 2)
        self.assertEqual(self.collect(*self.CREATE, "--dry-run").returncode, 0)
        self.assertEqual(FakeApi.posted, [])
        self.assertFalse((self.out / "essai" / "etude.json").exists())


class Lecture(unittest.TestCase):
    def test_apercu_et_resultats(self):
        doc = {"status_code": 20000, "collected_at": "2026-12-23T10:00:00+00:00", "result": [{"items": GOOGLE}]}
        ia = rv.ai_answer(doc)
        self.assertEqual(ia["texte"], "Titre\nTexte\n\nSuite")
        self.assertEqual([s["site"] for s in ia["sources"]], ["service-public.fr", "cabinet-avocat.fr"])
        rows = rv.serp_rows(doc)
        self.assertEqual([r["type"] for r in rows], ["organic", "local_pack", "people_also_ask", "people_also_ask"])
        self.assertEqual(rows[0]["site"], "exemple.fr")
        self.assertEqual(rows[2]["question"], "Question ?")

    def test_surlignage_retire(self):
        md = "Un ` [Highlight start] licenciement [Highlight end] ` abusif"
        self.assertEqual(rv.ai_text({"markdown": md}), "Un licenciement abusif")
        md = "Lyon,  [Début de la mise en surbrillance] le plus fiable [Fin de la mise en surbrillance] ."
        self.assertEqual(rv.ai_text({"markdown": md}), "Lyon, le plus fiable .")

    def test_prix_avec_operateur(self):
        etude = {"location_code": 1, "langue": "fr", "appareils": ["mobile"], "profondeur": 10, "mode_ia_max": 0}
        prix = []
        for texte in ("divorce : guide", "site:avocat.fr divorce"):
            jobs = rv.build_jobs({**etude, "requetes": [{"requete_id": "a", "texte": texte}]})
            prix.append(rv.job_price("google", jobs["google"]["a_mobile"]))
        self.assertAlmostEqual(prix[1], 5 * prix[0])

    def test_caracteres_encodes(self):
        self.assertEqual(rv.api_keyword("50 % + prime"), "50 %25 %2B prime")

    def test_accents_distincts(self):
        self.assertNotEqual(rv.requete_id("congé payé"), rv.requete_id("conge paye"))


if __name__ == "__main__":
    unittest.main()
