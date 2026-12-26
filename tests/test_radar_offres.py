"""Étude d'un site : réponses simulées, sans réseau ni dépense."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import radar_offres as ro
import run_action
from univers_mots_cles import DataForSEO, Store

CONSOLE = Path(__file__).resolve().parent.parent / "console"
MOTS = [{"total_count": 812, "metrics": {"organic": {"etv": 1000.4}, "paid": {"etv": 20, "count": 3}}, "items": [
    {"keyword_data": {"keyword": "logiciel devis", "keyword_info": {"search_volume": 900, "cpc": 8.1}, "search_intent_info": {"main_intent": "commercial"}},
     "ranked_serp_element": {"serp_item": {"type": "paid", "rank_group": 2, "etv": 40.5, "url": "https://outil.fr/devis"}}},
    {"keyword_data": {"keyword": "outil connexion", "keyword_info": None}, "ranked_serp_element": {"serp_item": {"type": "organic", "rank_group": 1, "etv": 10}}}]}]
ACCUEIL = """# Le logiciel de devis des artisans
Créez vos devis et vos factures en deux minutes, depuis le chantier ou le bureau.
## Essai gratuit, sans engagement
[Tarifs](/tarifs) [Blog tarifs](/blog/tarifs-2026) [Nos produits](https://www.outil.fr/produits) [Ailleurs](https://autre.fr/tarifs) [Pricing](/en/pricing)"""
TARIFS = "# Nos tarifs\n## Solo\n29\n€ HT / mois\n## Équipe\nÀ partir de **69,99 €** HT/mois"


def page(md, code=200):
    return [{"items": [{"status_code": code, "page_as_markdown": md, "page_content": {"header": {"primary_content": [{"text": "Prix", "url": "https://outil.fr/tarifs#haut"}]}}}]}]


class FausseApi(DataForSEO):
    def __init__(self, pages):
        super().__init__("a", "b", 1)
        self.appels, self.pages = [], pages

    def _request(self, endpoint, body=None, retries=4):
        t = body[0]
        self.appels.append((endpoint, t.get("url"), bool(t.get("enable_javascript"))))
        self.spent += 0.001
        r = MOTS if endpoint == ro.MOTS else self.pages.get((t["url"], bool(t.get("enable_javascript")))) or self.pages.get(t["url"])
        return {"tasks": [{"status_code": 20000, "result": r or page("", 403)}]}


class Etude(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.store = Store(Path(d.name), "r1")

    def etudier(self, api, dom="outil.fr"):
        return ro.etudier(ro.CollecteOffres(api, self.store, 2250, "fr"), dom)

    def test_etude_complete(self):
        api = FausseApi({"https://outil.fr/": page(ACCUEIL), ("https://outil.fr/tarifs", False): page("# Nos tarifs\n" + "Chargement de la grille " * 8), ("https://outil.fr/tarifs", True): page(TARIFS + " " * 5 + "\nTexte " * 20)})
        s = self.etudier(api)
        self.assertEqual((s["mots_total"], s["visites"], s["visites_pub"], len(s["mots"]), s["mots"][0]["publicite"]), (812, 1000.4, 20, 2, True))
        self.assertEqual([(p["offre"], p["prix"], p["periode"], p["taxe"], p["a_partir"]) for p in s["prix"]], [("Solo", 29, "mois", "HT", False), ("Équipe", 69.99, "mois", "HT", True)])
        self.assertEqual((s["titre"], s["signes"]), ("Le logiciel de devis des artisans", ["essai gratuit", "sans engagement"]))
        lues = [u for _, u, _ in api.appels]
        self.assertIn("https://www.outil.fr/produits", lues)
        self.assertFalse([u for u in lues if u and ("blog" in u or "autre" in u or "/en/" in u)])
        self.assertLessEqual(len(api.appels), 1 + ro.PAGES_MAX)
        self.etudier(encore := FausseApi({}))
        self.assertEqual(encore.appels, [])  # reprise sans repayer
        rows = ro.lignes_bq("r1", 2250, {"collected_at": "2026-12-26T10:00:00+00:00", "cout": 0.03, "sites": [s]})
        self.assertEqual([len(rows[t]) for t in ro.TABLES], [1, 2, 2])

    def test_site_qui_refuse(self):
        s = self.etudier(FausseApi({}))
        self.assertEqual((s["pages"], s["prix"], s["titre"], len(s["mots"])), ([], [], None, 2))

    def test_ce_qui_n_est_pas_un_prix(self):
        for t in ("Livraison offerte dès 50 € d'achat", "Chiffre d'affaires jusqu'à 77 700 €", "Amende de 15 € par facture", "Plus de 5 millions € levés", "Économisez 200 € par an", "0 € pour toujours", "SAS au capital de 10 000 €", "300 € par client signé"):
            self.assertEqual(ro.relever_prix(t), [], t)

    def test_lien_mal_ecrit_ignore(self):
        md = ACCUEIL + "\n[Prix](https://[adresse]/tarifs) [Prix](http://[::1/tarifs) [Prix](//[/prix) [Offre](mailto:a@b.fr)"
        abimee = page(md)
        abimee[0]["items"][0]["page_content"]["main_topic"] = [None, {"h_title": None, "primary_content": [None, {"url": 5, "text": "Prix"}, {"url": "https://[x/prix"}], "table_content": None}]
        abimee[0]["items"][0]["page_content"]["offers"] = [None, {"name": None, "price": "abc"}, {"name": "Pack", "price": "1 299,00 €"}]
        s = self.etudier(FausseApi({"https://outil.fr/": abimee, "https://outil.fr/tarifs": page(TARIFS + "\nTexte " * 20)}))
        self.assertEqual([p["prix"] for p in s["prix"]], [29, 69.99, 1299])

    def test_un_site_en_panne_n_arrete_pas_les_autres(self):
        vrai, dossier = ro.etudier, tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(dossier.name)
        def etudier(c, dom):
            if dom == "casse.fr":
                raise ValueError("Invalid IPv6 URL")
            return vrai(c, dom)
        api = FausseApi({"https://outil.fr/": page(ACCUEIL)})
        with mock.patch.dict(os.environ, {"DATAFORSEO_LOGIN": "a", "DATAFORSEO_PASSWORD": "b"}), mock.patch.object(ro, "etudier", etudier), mock.patch.object(ro, "DataForSEO", lambda *a: api):
            self.assertEqual(ro.main(["--sites", "casse.fr ; outil.fr", "--no-gcs", "--run-id", "r9"]), 0)
        r = json.loads(Path("resultats/radar_offres/r9/offres.json").read_text())
        self.assertEqual(([s["site"] for s in r["sites"]], len(r["erreurs"])), (["outil.fr"], 1))

    def test_page_sans_texte_mis_en_forme(self):
        c = {"main_topic": [{"h_title": "Formule Solo", "level": 2, "primary_content": [{"text": "Pour démarrer seul, sans engagement et sans installation sur votre poste."}, {"text": "19 € HT/mois"}],
                             "table_content": [{"body": [{"row_cells": [{"text": "Formule Équipe"}, {"text": "49 €/mois"}]}]}]}], "offers": [{"name": "Kit", "price": 12, "price_currency": "EUR"}]}
        p = ro.page_lue([{"items": [{"status_code": 200, "page_content": c}]}])
        self.assertEqual([(x["offre"], x["prix"]) for x in ro.prix_page(p)], [("Kit", 12.0), ("Formule Solo", 19.0), ("Formule Équipe", 49.0)])

    def test_formats_de_prix(self):
        cas = {"Matelas confort 140x190 | 249€90 | ~~399 €~~": (249.9, "EUR", None), "Plan at £1,250 inc. VAT": (1250, "GBP", None), "Boiler cover from £12.50 per month": (12.5, "GBP", "mois"),
               "Intervention 90€ de l'heure": (90, "EUR", "heure"), "Pack 1 499 € par an": (1499, "EUR", "an"), "$1,299.99 / year": (1299.99, "USD", "an")}
        for t, attendu in cas.items():
            self.assertEqual([(p["prix"], p["devise"], p["periode"]) for p in ro.relever_prix(t)], [attendu], t)

    def test_un_prix_repete_compte_une_fois(self):
        md = "## Offre TPE\n58,20 € HT / mois\n## Questions\nLe premier utilisateur coûte 58,20 € HT par mois avec un engagement.\nPrix : 58,20 €\nPaiement annuel de 300 €"
        self.assertEqual([(p["offre"], p["prix"], p["periode"]) for p in ro.relever_prix(md)], [("Offre TPE", 58.2, "mois"), ("Questions", 300, "an")])
        self.assertEqual([p["offre"] for p in ro.relever_prix("Matelas doux 90x190 : 99 €\nSommier en pin 90x190 : 99 €")], ["Matelas doux 90x190", "Sommier en pin 90x190"])

    def test_nom_de_formule_sans_titre(self):
        md = "# Des prix pour tous\nAnnuel (jusqu'à -22%)\nPro\nUne gestion simple, un chiffrage juste et professionnel\n32€\nHT / mois\nPopulaire\nPremium\nPour les équipes qui grandissent vite\n52€\nHT / mois"
        self.assertEqual([(p["offre"], p["prix"], p["periode"]) for p in ro.relever_prix(md)], [("Pro", 32, "mois"), ("Premium", 52, "mois")])

    def test_plafond(self):
        self.assertLess(ro.estimer(1)["total"], 0.04)
        self.assertLessEqual(ro.estimer(20)["total"], 0.7)
        with mock.patch.dict(os.environ, {"DATAFORSEO_LOGIN": "a", "DATAFORSEO_PASSWORD": "b"}), self.assertRaises(SystemExit) as e:
            ro.main(["--sites", "a.fr;b.fr;c.fr", "--max-cost", "0.05", "--no-gcs"])
        self.assertIn("rien n'a été dépensé", str(e.exception))
        with self.assertRaises(SystemExit):
            ro.main(["--sites", "pas un site", "--dry-run"])

    def test_action(self):
        cmds, ctx = run_action.plan("radar_offres", run_action.validate("radar_offres", {"sites": "a.fr ; b.fr"}))
        self.assertIn("--sites=a.fr ; b.fr", cmds[0])
        self.assertTrue(ctx["gcs"].endswith(f"radar_offres/{ctx['run_id']}/"))


class Lecture(unittest.TestCase):
    def node(self, code):
        r = subprocess.run(["node", "--input-type=module", "-e", f"const M = await import({json.dumps((CONSOLE / 'lib/offres.js').as_uri())}); console.log(JSON.stringify((() => {{ {code} }})()));"],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_nom_du_site(self):
        self.assertEqual(self.node("return [['payfit connexion','payfit.com'],['pay fit','payfit.com'],['logiciel paie','payfit.com'],['boxing shop uk','boxing-shop.co.uk'],['e shine','app.shine.fr']].map(([a,b])=>M.parleDuSite(a,b));"),
                         [True, True, False, True, True])

    def test_prix_repere(self):
        p = "const p=(prix,periode=null)=>({prix,periode,devise:'EUR',taxe:null});"
        self.assertEqual(self.node(p + "return [M.prixRepere([p(500),p(29,'mois'),p(9,'mois'),p(90,'an')]).montant, M.prixRepere([p(10),p(300),p(500)]).montant, M.prixRepere([])];"), [29, 300, None])
        self.assertEqual(self.node(p + "const o={...p(2,'mois'),phrase:'2 € par compte en plus'}; return M.prixRepere([o,p(58,'mois')].map((x)=>({...x,option:M.estOption(x)}))).montant;"), 58)

    def test_visites_proches_d_un_achat(self):
        r = self.node("""const m=(mot,visites,intention)=>({site:'payfit.com',location_code:1,mot,visites,intention});
          return M.etudes([{site:'payfit.com',location_code:1,visites:1000,visites_pub:0,signes:'essai gratuit',parties:null,pages:''}],
            [m('payfit',50,'navigational'),m('logiciel paie',30,'commercial'),m('smic 2026',20,'informational')],[])[0];""")
        self.assertEqual((r["trafic"]["marque"], r["trafic"]["achat"], r["signes"], r["parties"], r["repere"]), (500, 300, ["essai gratuit"], [], None))


if __name__ == "__main__":
    unittest.main()
