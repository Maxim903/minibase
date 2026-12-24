"""Pays, villes, langues et secteurs, sans réseau."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import lieux  # noqa: E402
import rapport_theme as rt  # noqa: E402
import run_action  # noqa: E402
from keyword_360 import normalize, slug_of  # noqa: E402
from univers_mots_cles import ads_keyword  # noqa: E402


def lieu(code, nom, typ, parent, iso="FR"):
    return {"location_code": code, "location_name": nom, "location_type": typ, "location_code_parent": parent, "country_iso_code": iso}


class Lieux(unittest.TestCase):
    def test_construction(self):
        france, lyon = lieu(2250, "France", "Country", None), lieu(1006410, "Lyon,Auvergne-Rhone-Alpes,France", "City", 9)
        serp = [france, lyon, lieu(3, "69001,France", "Postal Code", 2250), lieu(4, "Minsk District,Belarus", "District", 5, "BY")]
        labs = [{**france, "available_languages": [{"language_code": "fr"}]}]
        pays, details = lieux.construire(serp, [france], labs)
        fr = next(p for p in pays if p["iso"] == "FR")
        self.assertEqual((fr["code"], fr["services"], fr["langues_labs"], fr["villes"]), (2250, 3, ["fr"], 1))
        self.assertEqual([(r["code"], r["nom"], r["region"], r["services"]) for r in details["FR"]],
                         [(1006410, "Lyon", "Auvergne-Rhone-Alpes", lieux.SERP)])
        self.assertIsNone(next(p for p in pays if p["iso"] == "BY")["code"])
        self.assertFalse(lieux.controler(pays, details)[0])  # liste trop courte : rien ne serait écrit

    def test_langues_par_service(self):
        self.assertEqual(lieux.langue_ads("fr"), {"language_code": "fr"})
        self.assertEqual(lieux.langue_ads("he"), {"language_code": "iw"})
        self.assertEqual(lieux.langue_ads("zh-CN"), {"language_code": "zh_CN"})
        self.assertEqual(lieux.langue_ads("sq"), {})
        self.assertEqual((lieux.langue_google("nb"), lieux.langue_ia("nb")), ("no", "no"))
        self.assertEqual((lieux.langue_ia("pt", 2076), lieux.langue_ia("pt", 2620), lieux.langue_ia("wo")), ("pt-BR", "pt-PT", "wo"))
        self.assertIsNone(lieux.langue_ia("gaa"))

    def test_alphabets(self):
        self.assertEqual(normalize("L'été : Congés  payés !"), "l ete conges payes")
        for t in ("طلاق في المغرب", "離婚 弁護士", "развод через суд", "भारत में तलाक"):
            self.assertEqual(len(normalize(t).split()), len(t.split()))
            self.assertRegex(slug_of(t), r"^mot-[0-9a-f]{10}$")
            self.assertEqual(ads_keyword(t), t)
        self.assertEqual(slug_of("Congés payés"), "conges-payes")

    def test_motif_hors_latin(self):
        self.assertTrue(re.search(rt.motif([normalize("развод")]), normalize("Быстрый развод")))
        self.assertTrue(re.search(rt.motif([normalize("離婚")]), normalize("東京離婚弁護士")))


class Console(unittest.TestCase):
    def test_douze_fonctions_au_plus(self):
        """Au-delà, Vercel (offre gratuite) refuse la mise en ligne."""
        self.assertLessEqual(len(list((ROOT / "console/api").glob("*.js"))), 12)


class Secteurs(unittest.TestCase):
    def test_noms_identiques_partout(self):
        js = (ROOT / "console/public/app.js").read_text(encoding="utf-8")
        noms = json.loads(re.search(r"const SECTEURS = (\[.*?\]);", js)[1])
        self.assertEqual(noms, [s["nom"] for s in rt.SECTEURS.values() if isinstance(s, dict) and "nom" in s])
        for n in noms:
            self.assertEqual(rt.definir_secteur(n)["nom"], n)

    def test_profil(self):
        self.assertEqual(rt.definir_secteur(None)["ref"], "droit positif")
        self.assertEqual(rt.definir_secteur("sante")["nom"], "Santé")
        libre = rt.definir_secteur("automobile")
        self.assertEqual((libre["nom"], libre["marche"], libre["ref"]), ("Automobile", "« Automobile »", "cadre de référence"))
        for s in [*rt.SECTEURS, "autre"]:
            if s != "_lisezmoi":
                for _, _, motif in rt.definir_theme("essai", None, s)["sous_themes"]:
                    re.compile(motif)

    def test_theme_connu_seulement_en_droit(self):
        self.assertEqual(rt.definir_theme("licenciement")["mots"], ["licenci"])
        self.assertEqual(rt.definir_theme("licenciement", None, "Formation")["mots"], ["licenciement"])

    def test_console(self):
        p = run_action.validate("famille_a_collecte", {"secteur": "Tourisme", "location": 2504, "langue": "ar", "ads_locations": "1009974"})
        cmd = run_action.plan("famille_a_collecte", p)[0][0]
        for a in ("--secteur=Tourisme", "--location=2504", "--lang=ar", "--ads-locations=1009974"):
            self.assertIn(a, cmd)
        cmd = run_action.plan("keyword_360", run_action.validate("keyword_360", {"keyword": "hôtel", "ville": 1006410}))[0][0]
        self.assertIn("--ville=1006410", cmd)
        self.assertIn("--location=2250", cmd)
        for mauvais in ({"secteur": "<b>x</b>"}, {"langue": "français"}, {"ads_locations": "Lyon"}):
            with self.assertRaises(run_action.InvalidParams):
                run_action.validate("famille_a_collecte", mauvais)


if __name__ == "__main__":
    unittest.main()
