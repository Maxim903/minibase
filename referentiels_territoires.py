#!/usr/bin/env python3
"""
Référentiels territoriaux : communes, ressorts des juridictions, zones DataForSEO.

  python3 referentiels_territoires.py --inspect   affiche la structure des sources publiques (aucune écriture)

Sources (publiques, gratuites) :
  - geo.api.gouv.fr : communes (code INSEE, département, population)
  - data.gouv.fr « Liste des juridictions compétentes pour les communes de France »
    (cour d'appel, tribunal judiciaire, tribunal de proximité, conseil de prud'hommes)
  - annuaire de l'administration (service-public.fr) : zones de compétence des juridictions
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import urllib.request

UA = {"User-Agent": "barometre-juridique/1.0 (referentiels)"}
JURIDICTIONS_DATASET = "6392017edf7251532fda4bab"


def get(url: str, timeout: int = 120) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def get_json(url: str):
    return json.loads(get(url))


def show_csv(raw: bytes, needles: tuple[str, ...]) -> None:
    text = raw.decode("utf-8-sig", errors="replace")
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        sep = dialect.delimiter
    except csv.Error:
        sep = ";"
    rows = list(csv.reader(io.StringIO(text), delimiter=sep))
    print(f"    séparateur {sep!r}, {len(rows)} lignes")
    if not rows:
        return
    print(f"    en-tête : {rows[0]}")
    for r in rows[1:6]:
        print(f"    ligne : {r}")
    widths = {len(r) for r in rows[1:]}
    print(f"    nombre de colonnes par ligne : {sorted(widths)[:10]}")
    for needle in needles:
        hits = [r for r in rows[1:] if any(needle.lower() == c.strip().lower() for c in r)][:3]
        for r in hits:
            print(f"    [{needle}] {r}")


def inspect() -> None:
    print("== data.gouv.fr : juridictions compétentes par commune")
    d = get_json(f"https://www.data.gouv.fr/api/1/datasets/{JURIDICTIONS_DATASET}/")
    print(f"  {d['title']} · mis à jour {d.get('last_update')} · {(d.get('organization') or {}).get('name')}")
    print("  " + (d.get("description") or "")[:1500].replace("\n", "\n  "))
    for r in d.get("resources", []):
        print(f"  - {r['title']} · {r['format']} · {r.get('filesize')} o · {r['last_modified'][:10]} · {r['url']}")
    for r in d.get("resources", []):
        if (r.get("format") or "").lower() in ("csv", "txt") or r["url"].lower().endswith(".csv"):
            print(f"  >> {r['title']}")
            try:
                show_csv(get(r["url"]), ("75056", "Paris", "69123", "Lyon", "13055", "Marseille", "92050"))
            except Exception as exc:  # inspection : on continue
                print(f"    ✗ {exc}")
    print("\n  Discussions :")
    try:
        disc = get_json(f"https://www.data.gouv.fr/api/1/discussions/?for={JURIDICTIONS_DATASET}&page_size=20")
        for t in disc.get("data", []):
            print(f"  - {t['title']} ({t['created'][:10]}, {'close' if t.get('closed') else 'ouverte'})")
            for m in t.get("discussion", [])[:4]:
                print(f"      · {m['posted_on'][:10]} {m['content'][:400]!r}")
    except Exception as exc:
        print(f"    ✗ {exc}")

    print("\n== data.gouv.fr : recherche des ressorts des juridictions administratives et de l'annuaire")
    for q in ("tribunaux administratifs ressort", "annuaire de l'administration base de données locales",
              "juridictions administratives"):
        try:
            res = get_json("https://www.data.gouv.fr/api/1/datasets/?page_size=6&q=" + urllib.request.quote(q))
            print(f"  « {q} »")
            for ds in res.get("data", []):
                print(f"   - {ds['id']} · {ds['title']} · {(ds.get('organization') or {}).get('name')} · "
                      f"{ds.get('last_update', '')[:10]}")
                for r in ds.get("resources", [])[:6]:
                    print(f"       {r['format']} · {r.get('filesize')} o · {r['title']} · {r['url']}")
        except Exception as exc:
            print(f"    ✗ {exc}")

    print("\n== annuaire service-public : tribunaux administratifs (zones de compétence)")
    base = "https://api-lannuaire.service-public.fr/api/explore/v2.1/catalog/datasets/api-lannuaire-administration/records"
    for pivot in ("ta", "cour_appel", "tribunal_judiciaire", "prudhommes", "caa"):
        try:
            res = get_json(f"{base}?limit=2&where=" + urllib.request.quote(f'pivot like "{pivot}"'))
            print(f"  pivot {pivot} : {res.get('total_count')} fiche(s)")
            for rec in res.get("results", [])[:1]:
                print("    clés : " + ", ".join(sorted(rec)))
                for k in ("nom", "pivot", "competence", "zone_competence", "code_insee_commune", "adresse"):
                    if k in rec:
                        print(f"    {k} : {str(rec[k])[:600]}")
        except Exception as exc:
            print(f"    ✗ {exc}")

    print("\n== geo.api.gouv.fr : communes")
    try:
        communes = get_json("https://geo.api.gouv.fr/communes?fields=nom,code,codeDepartement,codeRegion,population,codesPostaux&format=json")
        print(f"  {len(communes)} communes ; exemple : {communes[0]}")
        print(f"  population totale : {sum(c.get('population') or 0 for c in communes):,}")
    except Exception as exc:
        print(f"    ✗ {exc}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--inspect", action="store_true", help="afficher la structure des sources, sans rien écrire")
    a = p.parse_args()
    if a.inspect:
        inspect()
    else:
        sys.exit("Indiquez --inspect (le chargement des référentiels arrive à l'étape suivante).")


if __name__ == "__main__":
    main()
