"""Radar des marchés : recherche payante simulée, tri par marché, note et lecture sans table."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import radar
import run_action
from univers_mots_cles import BudgetExceeded, DataForSEO, Store

CONSOLE = Path(__file__).resolve().parent.parent / "console"


def item(kw, volume=1000, cpc=5.0, conc=0.5, **plus):
    return {"keyword": kw, "keyword_info": {"search_volume": volume, "cpc": cpc, "competition": conc, "monthly_searches": [
        {"year": 2026, "month": m, "search_volume": volume} for m in range(12, 0, -1)]}, "search_intent_info": {"main_intent": "commercial"}, **plus}


class FausseApi(DataForSEO):
    def __init__(self, items, plafond=1.0, cout=0.132):
        super().__init__("a", "b", plafond)
        self.items, self.cout, self.appels = items, cout, []

    def _request(self, endpoint, body=None, retries=4):
        t = body[0]
        self.appels.append(t)
        self.spent += self.cout
        lot = self.items[t["offset"]:t["offset"] + t["limit"]]
        return {"tasks": [{"status_code": 20000, "cost": self.cout, "result": [{"total_count": len(self.items), "items": lot}]}]}


def args(**k):
    return mock.Mock(**{"location": 2250, "lang": "fr", "nombre": 2000, "clic_min": 3.0, "concurrence_min": 40, "volume_min": 200, "volume_max": 10000, "contient": "", **k})


class Recherche(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.store = Store(Path(d.name), "r1")

    def test_pages_et_reprise_sans_repayer(self):
        api = FausseApi([item(f"mot {i}") for i in range(1500)])
        r = radar.chercher(api, self.store, args())
        self.assertEqual((len(r["lignes"]), r["disponibles"], len(api.appels)), (1500, 1500, 2))
        encore = FausseApi([])
        self.assertEqual(len(radar.chercher(encore, self.store, args())["lignes"]), 1500)
        self.assertEqual(encore.appels, [])

    def test_tarif_plus_haut_que_prevu(self):
        api = FausseApi([item(f"mot {i}") for i in range(5000)], plafond=0.5, cout=0.3)
        r = radar.chercher(api, self.store, args(nombre=3000))
        self.assertEqual(len(api.appels), 1)  # 0,30 $ déjà dépensés et 0,30 $ à venir dépasseraient 0,50 $
        self.assertIn("plafond atteint", r["erreurs"][0])

    def test_plafond_trop_bas_n_appelle_rien(self):
        api = FausseApi([item("x")], plafond=0.05)
        with self.assertRaises(BudgetExceeded):
            radar.chercher(api, self.store, args())
        self.assertEqual(api.appels, [])

    def test_filtres(self):
        self.assertEqual(len(radar.filtres(args(volume_max=0))), 5)
        self.assertEqual(radar.filtres(args())[-1], ["keyword_info.search_volume", "<=", 10000])
        self.assertEqual(radar.filtres(args(contient="50%_Off"))[-1], ["keyword", "like", "%50  off%"])

    def test_lignes_conformes_aux_tables(self):
        x = radar.ligne(item("Élection CSE", 2400, 6.89, 0.45))
        self.assertEqual((x["keyword_norm"], x["concurrence"], x["intent"], x["serie"][:12], len(x["serie"].split())), ("election cse", 45, "commercial", "2026-01:2400", 12))
        self.assertIsNone(radar.ligne(item("sans prix", cpc=None)))
        rows = radar.lignes_bq("r1", args(), {"collected_at": "2026-12-26T10:00:00+00:00", "lignes": [x], "disponibles": 1, "cout": 0.1}, "gs://b/")
        self.assertEqual(rows["radar"][0]["location_code"], 2250)

    def test_plafond_refuse_avant_tout_appel(self):
        with mock.patch.dict(os.environ, {"DATAFORSEO_LOGIN": "a", "DATAFORSEO_PASSWORD": "b"}), self.assertRaises(SystemExit) as e:
            radar.main(["--nombre", "5000", "--max-cost", "0.1", "--no-gcs"])
        self.assertIn("rien n'a été dépensé", str(e.exception))


class Console(unittest.TestCase):
    def test_action(self):
        cmds, ctx = run_action.plan("radar", run_action.validate("radar", {"contient": "-x"}))
        self.assertIn("--contient=-x", cmds[0])
        self.assertIn("--load", cmds[0])
        self.assertIn("--clic-min=3.0", cmds[0])
        self.assertTrue(ctx["gcs"].endswith(f"radar/{ctx['run_id']}/"))

    def node(self, code):
        r = subprocess.run(["node", "--input-type=module", "-e", f"""const M = await import({json.dumps((CONSOLE / 'lib/radar.js').as_uri())});
const mot = (keyword, plus = {{}}) => ({{ location_code: 2250, keyword, volume: 1000 + keyword.length, cpc: 5, concurrence: 60, intent: "informationnel", enchere_basse: null, enchere_haute: null, serie: null, source: "collectes", ...plus }});
console.log(JSON.stringify((() => {{ {code} }})()));"""], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_chaque_recherche_dans_son_marche(self):
        cas = {"élection cse": "cse", "document unique d'évaluation des risques professionnels": "cse", "assurance décennale auto entrepreneur": "assurance",
               "contrat obsèque": "assurance", "avocat droit du travail": "avocat", "demande de kbis": "officiel", "formation vtc": "formation",
               "logiciel de paie": "gestion", "domiciliation d'entreprise": "creation", "étude de marché": "etudes", "goodies personnalisés": "evenement",
               "punaise de lit comment traiter": "travaux", "axa mutuelle santé": None, "bilan de compétences gratuit": None, "formation en alternance": None}
        vu = self.node(f"return Object.fromEntries({json.dumps(list(cas))}.map((k) => [k, M.radar([mot(k)]).pays[0].marches[0]?.marche ?? null]));")
        self.assertEqual(vu, cas)

    def test_marche_inconnu_regroupe_sans_inventer_de_conditions(self):
        vu = self.node("return M.radar(['cercueil bois', 'cercueil blanc', 'prix cercueil', 'xylophone'].map((k) => mot(k))).pays[0].marches.map((m) => [m.nom, m.nb, m.acces, m.condition ?? null]);")
        self.assertEqual(sorted(vu), [["Autour de « cercueil »", 3, "inconnu", None]])
        self.assertEqual(self.node("return M.radar([mot('xylophone')]).pays[0].isolees.nb;"), 1)

    def test_pays_jamais_melanges(self):
        vu = self.node("""return M.radar([mot('étude de marché'), mot('finance for a car', { location_code: 2826 }), mot('invisalign', { location_code: 2826 }), mot('market research', { location_code: 2826 })])
          .pays.map((p) => [p.location_code, p.lues, p.marches.map((m) => [m.marche, m.acces]).sort()]);""")
        self.assertEqual(vu, [[2826, 3, [["credit", "reglemente"], ["etudes", "inconnu"], ["sante", "inconnu"]]], [2250, 1, [["etudes", "libre"]]]])

    def test_orthographe_lisible_et_marques(self):
        serie = " ".join(f"2026-{m:02d}:5" for m in range(1, 13))
        vu = self.node(f"""const v = (k) => mot(k, {{ volume: 9000, serie: '{serie}' }});
          const p = M.radar([v('insurance q'), v('car insurance quote'), v('car insurance quotes gocompare'), v('insurance car quote'), mot('car insurance'), mot('car insurance uk'), mot('abritel')]).pays[0];
          return [p.marches[0].mots.map((x) => x.keyword), p.ecartes[0].exemples];""")
        self.assertIn("car insurance quote", vu[0])
        self.assertEqual(vu[1], ["abritel"])

    def test_note(self):
        stable, pic = " ".join(f"2026-{m:02d}:1000" for m in range(1, 13)), " ".join(f"2026-{m:02d}:{12000 if m == 6 else 10}" for m in range(1, 13))
        a, b, c = self.node(f"return ['{stable}', '{pic}', null].map((serie) => M.radar([mot('étude de marché', {{ serie }})]).pays[0].marches[0]);")
        self.assertEqual([x["points"]["regularite"] for x in (a, b, c)], [20, 0, 10])
        self.assertEqual(a["note"], sum(a["points"].values()))
        self.assertEqual(self.node("return M.radar([mot('assurance habitation')]).pays[0].marches[0].points.acces;"), 0)

    def test_requete_avec_et_sans_table_radar(self):
        avec, sans = self.node("const t = (n, d = 'u') => `${d}.${n}`; return [M.sql(t, true), M.sql(t, false)];")
        self.assertIn("FROM u.radar", avec)
        self.assertNotIn("u.radar", sans)


if __name__ == "__main__":
    unittest.main()
