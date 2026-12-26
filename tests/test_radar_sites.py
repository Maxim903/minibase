"""Sites d'un marché : réponses simulées, sans réseau ni dépense."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import radar_sites as rs
import run_action
from univers_mots_cles import DataForSEO, Store

CONSOLE = Path(__file__).resolve().parent.parent / "console"
LABS = [{"items": [
    {"domain": "www.serrurier-dupont.fr", "median_position": 4, "etv": 120.5, "keywords_positions": {"serrurier": [4], "serrurier paris": [2]}},
    {"domain": "pagesjaunes.fr", "median_position": 1, "etv": 9000, "keywords_positions": {"serrurier": [1]}}]}]
PAGE = [{"items": [
    {"type": "paid", "domain": "www.depanne-vite.fr", "title": "Serrurier 24h/24 - devis gratuit", "url": "https://www.depanne-vite.fr/x"},
    {"type": "organic", "domain": "serrurier-dupont.fr", "title": "Serrurier Dupont, artisan à Paris", "url": "https://serrurier-dupont.fr/", "rank_group": 1},
    {"type": "organic", "domain": "google.com", "title": "Masqué", "url": "https://www.google.com/goto?url=x", "breadcrumb": "https://www.cles-express.fr › page"},
    {"type": "local_pack", "domain": None, "title": "Sans site"},
    {"type": "popular_products", "items": [{"title": "Serrure", "seller": "Leroy Merlin", "price": {"current": 49.9, "currency": "EUR"}},
                                           {"title": "Clé", "seller": "Serrurier Dupont"}, {"title": "Sans vendeur"}]},
    {"type": "people_also_ask", "items": [{"title": "Quel prix ?"}]}]}]


class FausseApi(DataForSEO):
    def __init__(self, refus=()):
        super().__init__("a", "b", 0.2)
        self.appels, self.refus = [], refus

    def _request(self, endpoint, body=None, retries=4):
        self.appels.append((endpoint, body[0]))
        self.spent += 0.004
        if endpoint in self.refus:
            return {"tasks": [{"status_code": 40501, "status_message": "Invalid Field", "result": None}]}
        return {"tasks": [{"status_code": 20000, "result": LABS if endpoint == rs.CONCURRENTS else PAGE}]}


class Collecte(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.store = Store(Path(d.name), "r1")

    def collecter(self, api):
        return rs.collecter(rs.CollecteSites(api, self.store, 2250, "fr"), ["Serrurier", "serrurier paris"], 1)

    def test_sites_rassembles(self):
        api = FausseApi()
        r = self.collecter(api)
        s = {x["site"]: x for x in r["sites"]}
        self.assertEqual(set(s), {"serrurier-dupont.fr", "pagesjaunes.fr", "depanne-vite.fr", "cles-express.fr", "Leroy Merlin"})
        d = s["serrurier-dupont.fr"]
        self.assertEqual((d["trafic"], d["rang"], sorted(d["recherches"]), d["boutique"], d["publicite"]), (120.5, 4, ["serrurier", "serrurier paris"], True, False))
        self.assertEqual((s["Leroy Merlin"]["domaine"], s["Leroy Merlin"]["prix"]), (None, "49.9 EUR"))
        self.assertTrue(s["depanne-vite.fr"]["publicite"])
        self.assertEqual(r["sites"][0]["site"], "depanne-vite.fr")
        self.collecter(encore := FausseApi())
        self.assertEqual((len(api.appels), encore.appels), (2, []))  # reprise sans repayer

    def test_un_refus_de_labs_garde_les_pages(self):
        r = self.collecter(FausseApi(refus={rs.CONCURRENTS}))
        self.assertIn("depanne-vite.fr", [x["site"] for x in r["sites"]])
        self.assertIn("Invalid Field", r["erreurs"][0])

    def test_lignes_conformes_aux_tables(self):
        r = {**self.collecter(FausseApi()), "collected_at": "2026-12-26T10:00:00+00:00", "cout": 0.05}
        rows = rs.lignes_bq("r1", mock.Mock(location=2250, lang="fr", marche=" Travaux, dépannage "), r, "gs://b/")
        self.assertEqual((rows["radar_sites_runs"][0]["marche_norm"], rows["radar_sites"][0]["marche"]), ("travaux depannage", "Travaux, dépannage"))

    def test_plafond_et_estimation(self):
        self.assertLess(rs.estimer(5)["total"], 0.05)
        with mock.patch.dict(os.environ, {"DATAFORSEO_LOGIN": "a", "DATAFORSEO_PASSWORD": "b"}), self.assertRaises(SystemExit) as e:
            rs.main(["--marche", "Travaux", "--recherches", "a b;c d;e f;g h;i j", "--max-cost", "0.03", "--no-gcs"])
        self.assertIn("rien n'a été dépensé", str(e.exception))

    def test_action(self):
        cmds, ctx = run_action.plan("radar_sites", run_action.validate("radar_sites", {"marche": "Travaux, dépannage", "recherches": "-x ; y"}))
        self.assertIn("--recherches=-x ; y", cmds[0])
        self.assertTrue(ctx["gcs"].endswith(f"radar_sites/{ctx['run_id']}/"))


class Types(unittest.TestCase):
    def node(self, code):
        r = subprocess.run(["node", "--input-type=module", "-e", f"const M = await import({json.dumps((CONSOLE / 'lib/sites.js').as_uri())}); console.log(JSON.stringify((() => {{ {code} }})()));"],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_type_de_site(self):
        cas = [("service-public.gouv.fr", "Kbis", "public"), ("www2.amazon.fr", "", "plateforme"), ("pagesjaunes.fr", "Serrurier", "annuaire"), ("lemonde.fr", "Guide", "media"), ("leblogdudirigeant.com", "Devis", "media"),
               ("matelas-doux.fr", "Matelas pas cher, livraison offerte", "boutique"), ("serrurier-dupont.fr", "Artisan à Paris, devis", "service"),
               ("exemple.fr", "Les 10 meilleurs CRM", "annuaire"), ("exemple.fr", "Accueil", "inconnu"), ("boxing-shop.co.uk", "Gloves", "inconnu")]
        vu = self.node(f"return {json.dumps(cas)}.map(([domaine, titre]) => M.typeDe({{ domaine, titre }}));")
        self.assertEqual(vu, [c[2] for c in cas])

    def test_ordre_et_modeles(self):
        vu = self.node("""const s = (site, plus) => ({ run_key: "r", site, domaine: site, titre: "", presence: 1, trafic: 1, publicite: false, boutique: false, ...plus });
          return M.sitesParMarche([s("amazon.fr", { publicite: true, presence: 9 }), s("a.fr", { titre: "devis" }), s("b.fr", { publicite: true, titre: "devis" }), { ...s("perdu.fr"), run_key: "autre" }], [{ run_key: "r", marche: "X" }])[0].liste.map((x) => [x.site, x.modele]);""")
        self.assertEqual(vu, [["b.fr", True], ["a.fr", False], ["amazon.fr", False]])


if __name__ == "__main__":
    unittest.main()
