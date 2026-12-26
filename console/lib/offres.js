// Onglet « Radar » : étude d'un site (mots-clés, offre, prix). Dernière étude de chaque site, dans chaque pays.
import { plat } from "./opportunites.js";

const derniere = (t) => `SELECT run_key, site, location_code FROM ${t("radar_offres")} QUALIFY ROW_NUMBER() OVER (PARTITION BY site, location_code ORDER BY collected_at DESC) = 1`;

export const sqlOffres = (t) => `SELECT site, location_code, collected_at, mots_total, visites, visites_pub, mots_pub, titre, presentation, ARRAY_TO_STRING(parties, '\\n') AS parties,
    ARRAY_TO_STRING(signes, '\\n') AS signes, ARRAY_TO_STRING(pages, '\\n') AS pages
  FROM ${t("radar_offres")} QUALIFY ROW_NUMBER() OVER (PARTITION BY site, location_code ORDER BY collected_at DESC) = 1`;
export const sqlMots = (t) => `SELECT site, location_code, mot, volume, cpc, rang, visites, publicite, intention, url
  FROM ${t("radar_offres_mots")} JOIN (${derniere(t)}) USING (run_key, site, location_code) ORDER BY site, visites DESC`;
export const sqlPrix = (t) => `SELECT site, location_code, offre, prix, devise, periode, taxe, a_partir, phrase, page
  FROM ${t("radar_offres_prix")} JOIN (${derniere(t)}) USING (run_key, site, location_code) ORDER BY site, location_code, ordre`;

const colle = (x) => plat(x).replace(/[^a-z0-9]/g, "");
/** « payfit connexion » : l'internaute connaît déjà le site. Ce n'est pas une vente à gagner. */
export function parleDuSite(mot, site) {
  const morceaux = site.split("."), nom = colle(morceaux.length > 2 && /^(co|com|org|gouv)$/.test(morceaux.at(-2)) ? morceaux.at(-3) : morceaux.at(-2));
  return nom.length >= 3 && colle(mot).includes(nom);
}

const mediane = (l) => { const s = [...l].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

/** « 2 € par compte en plus » n'est pas le prix d'entrée. */
export const estOption = (p) => /\boptions?\b|supplementaire|en plus\b|par signature|\badd.?ons?\b|\bextra\b|additional/.test(plat(`${p.offre || ""} ${p.phrase || ""}`));

/** Prix de référence, prudent : première formule affichée, options à part (les prix arrivent dans l'ordre de la page), sinon prix du milieu des articles. */
export function prixRepere(tous) {
  const base = tous.filter((p) => !p.option), prix = base.length ? base : tous;
  for (const periode of ["mois", "an"]) {
    const l = prix.filter((p) => p.periode === periode);
    if (l.length) { const p = l[0]; return { montant: p.prix, devise: p.devise, periode, taxe: p.taxe, nb: l.length }; }
  }
  const l = prix.filter((p) => !p.periode);
  if (l.length) { const devise = l[0].devise, m = l.filter((p) => p.devise === devise); return { montant: Math.round(mediane(m.map((p) => p.prix)) * 100) / 100, devise, periode: null, taxe: null, nb: m.length }; }
  const p = prix[0];
  return p ? { montant: p.prix, devise: p.devise, periode: p.periode, taxe: p.taxe, nb: 1 } : null;
}

/** Visites qui peuvent finir en vente : part des mots-clés lus qui parlent d'achat, sans le nom du site, appliquée à toutes ses visites. */
export function visitesAchat(o, mots) {
  const somme = (l) => l.reduce((a, m) => a + (m.visites || 0), 0), total = (o.visites || 0) + (o.visites_pub || 0), lues = somme(mots);
  if (!lues || !total) return { total, marque: 0, achat: 0, part_lue: 0 };
  const marque = somme(mots.filter((m) => m.marque)), achat = somme(mots.filter((m) => !m.marque && ["commercial", "transactional"].includes(m.intention)));
  return { total, marque: (total * marque) / lues, achat: (total * achat) / lues, part_lue: Math.min(1, lues / total) };
}

export function etudes(offres, mots, prix) {
  const cle = (x) => `${x.location_code}|${x.site}`, ranger = (l) => { const m = new Map(); for (const x of l) m.get(cle(x))?.push(x) || m.set(cle(x), [x]); return m; };
  const parMots = ranger(mots), parPrix = ranger(prix), couper = (x) => (x ? x.split("\n") : []);
  const sans = ({ site, location_code, ...x }) => x;
  return offres.map((o) => {
    const m = (parMots.get(cle(o)) || []).map((x) => ({ ...sans(x), marque: parleDuSite(x.mot, o.site) })), p = (parPrix.get(cle(o)) || []).map((x) => ({ ...sans(x), option: estOption(x) }));
    return { ...o, parties: couper(o.parties), signes: couper(o.signes), pages: couper(o.pages), mots: m.slice(0, 40), prix: p, repere: prixRepere(p), trafic: visitesAchat(o, m) };
  });
}
