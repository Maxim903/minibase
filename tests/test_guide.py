"""Le guide de la console suit les actions et les onglets."""
import json
import re
import unittest
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "console/public"
ACTIONS = json.loads((PUBLIC.parent / "actions.json").read_text(encoding="utf-8"))
GUIDE = (PUBLIC / "guide.html").read_text(encoding="utf-8")
JS = (PUBLIC / "guide.js").read_text(encoding="utf-8")
INDEX = (PUBLIC / "index.html").read_text(encoding="utf-8")


class Guide(unittest.TestCase):
    def test_chaque_champ_est_explique(self):
        aides = set(re.findall(r'^  "([a-z0-9_.]+)": "', JS, re.M))
        utiles = set()
        for cle, action in ACTIONS.items():
            for p in action["params"]:
                trouve = next((k for k in (f"{cle}.{p['name']}", p["name"]) if k in aides), None)
                self.assertTrue(trouve, f"guide.js : champ {cle}.{p['name']} sans explication")
                utiles.add(trouve)
        self.assertEqual(aides - utiles, set(), "explications de champs disparus")

    def test_onglets_et_liens(self):
        onglets = set(re.findall(r'id="tab-([a-z]+)"', INDEX))
        self.assertEqual(set(re.findall(r'data-vue="([a-z]+)"', GUIDE)), onglets - {"guide"})
        self.assertLessEqual(set(re.findall(r'data-lancer="([a-z0-9_]+)"', GUIDE)), set(ACTIONS))
        self.assertLessEqual(set(re.findall(r'href="#([a-z-]+)"', GUIDE)), set(re.findall(r'id="([a-z-]+)"', GUIDE)))


if __name__ == "__main__":
    unittest.main()
