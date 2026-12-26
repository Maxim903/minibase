// Onglet « Radar » : type de chaque site trouvé sur un marché. Règles simples et lisibles ; un site inconnu reste « à préciser ».
import { plat } from "./opportunites.js";

const DOMAINES = [
  ["public", /(^|\.)(gouv\.fr|gov\.uk|gouv\.[a-z.]+|service-public\.(fr|gouv\.fr)|nhs\.uk|europa\.eu|legifrance\..*|ameli\.fr|urssaf\.fr|caf\.fr|francetravail\.fr|pole-emploi\.fr|impots\..*|infogreffe\.fr|inpi\.fr|bpifrance.*|ademe\.fr|anil\.org|cci\.fr|cma-france\.fr)$|(^|\.)(mairie|ville|prefecture|univ)-/],
  ["plateforme", /(^|\.)(amazon|ebay|etsy|leboncoin|cdiscount|aliexpress|temu|vinted|rakuten|manomano|google|youtube|facebook|instagram|linkedin|tiktok|pinterest|reddit|quora|x|twitter|apple|microsoft|malt|fiverr|udemy)\.[a-z.]+$/],
  ["annuaire", /(^|\.)(pagesjaunes|yelp|yell|mappy|trustpilot|tripadvisor|lesfurets|lelynx|meilleurtaux|selectra|capterra|appvizer|getapp|g2|hellosafe|gocompare|moneysupermarket|comparethemarket|confused|uswitch|checkatrade|trustatrader|bark|which|travaux|habitatpresto|companeo|quotatis|starofservice|allovoisins|doctolib|justacote|societe|pappers|indeed|hellowork|kompass|europages|booking|expedia|avis-verifies)\.[a-z.]+$|comparateur|compar(er|ateur|atif)/],
  ["media", /(^|\.)(wikipedia|lemonde|lefigaro|leparisien|bfmtv|ouest-france|francetvinfo|franceinfo|20minutes|lesechos|capital|linternaute|journaldunet|journaldunet|marieclaire|doctissimo|60millions-mag|quechoisir|commentcamarche|clubic|frandroid|01net|bbc|theguardian|forbes|moneysavingexpert|techradar|medium|hubspot|wikihow)\.[a-z.]+$|(^|\.)(blog|mag|magazine|actu)[.-]/],
];
const MOTS = [
  ["annuaire", /\b(comparatif|comparateur|top \d+|\d+ meilleurs?|meilleurs? \w+ (de |en )?20\d\d|annuaire|compare|best \d+)\b/],
  ["boutique", /\b(boutique|acheter|achat en ligne|livraison|pas cher|en stock|promo|soldes?|shop|store|buy|free delivery|sale)\b/],
  ["service", /\b(devis|agence|artisans?|intervention|depannage|entreprise de|cabinet|expert|specialiste|prestataire|accompagnement|formation|sur mesure|tarifs?|logiciel|rendez-vous|a domicile|services?|near you|quotes?|experts?|book)\b/],
];

export function typeDe(s) {
  const d = s.domaine || "", parDomaine = DOMAINES.find(([, r]) => r.test(d));
  if (parDomaine) return parDomaine[0];
  if (s.boutique) return "boutique";
  const texte = plat(`${s.titre || ""} ${s.annonce || ""}`), parMots = MOTS.find(([, r]) => r.test(texte));
  if (parMots) return parMots[0];
  return s.local ? "service" : "inconnu";
}

/** Sites rangés par marché. « modele » : il vend lui-même et paie sa publicité ou montre ses prix, donc son offre mérite d'être lue. */
export function sitesParMarche(lignes, runs) {
  const listes = new Map(runs.map((r) => [r.run_key, { ...r, liste: [] }]));
  for (const { run_key, ...s } of lignes) {
    const type = typeDe(s);
    listes.get(run_key)?.liste.push({ ...s, type, modele: ["boutique", "service", "inconnu"].includes(type) && Boolean(s.publicite || s.boutique) });
  }
  const force = (s) => (s.modele ? 2 : 0) + (["boutique", "service"].includes(s.type) ? 1 : 0);
  for (const r of listes.values()) r.liste.sort((a, b) => force(b) - force(a) || b.presence - a.presence || (b.trafic || 0) - (a.trafic || 0));
  return [...listes.values()];
}

/** Dernière collecte de chaque marché, dans chaque pays. */
export const sqlRuns = (t) => `SELECT run_key, collected_at, location_code, marche, marche_norm, ARRAY_LENGTH(recherches) AS recherches, pages, cout
  FROM ${t("radar_sites_runs")} QUALIFY ROW_NUMBER() OVER (PARTITION BY location_code, marche_norm ORDER BY collected_at DESC) = 1`;
export const sqlSites = (t) => `SELECT run_key, site, domaine, titre, url, ARRAY_LENGTH(recherches) AS presence, ARRAY_TO_STRING(ARRAY(SELECT r FROM UNNEST(recherches) r WITH OFFSET o ORDER BY o LIMIT 5), ', ') AS exemples,
    rang, trafic, publicite, annonce, boutique, prix, local
  FROM ${t("radar_sites")} WHERE run_key IN (SELECT run_key FROM (${sqlRuns(t)})) ORDER BY run_key, site`;
