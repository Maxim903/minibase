// Onglet « Opportunités » : trie les mots-clés collectés par offre vendable, sans dépense ni appel extérieur.
// La règle est volontairement lisible : chaque mot-clé va dans la première catégorie dont il contient un mot.

export const plat = (t) => String(t ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/’/g, "'").toLowerCase().trim();
const rx = (mots) => new RegExp(`(^|[^a-z0-9])(${mots})(?=$|[^a-z0-9])`);

/** Recherches écartées : elles deviennent les mots-clés à exclure dans Google Ads. */
export const EXCLUS = [
  ["marque", "Un site ou un organisme précis", "mon compte|connexion|login|espace \\w+|telephone|numero|horaires?|adresse|suivi|suivre|la ?poste|france travail|pole emploi|ameli|urssaf|caf|cnav|carsat|msa|impots?|gouv|antai|service.public|cpf|legifrance|assurance retraite|macif|maif|mma|axa|matmut|groupama|deepl|reverso|google|chatgpt"],
  ["gratuit", "Demande de gratuité", "gratuit\\w*|sans payer"],
  ["definition", "Définition, traduction, scolaire", "definition|def|signification|synonyme|traduction|traduire|anglais|wikipedia|qu.?est.ce|c.est quoi|dissertation|expose"],
  ["emploi", "Recherche d'emploi", "recrutement|recrute|stage|alternance|fiche metier|offres? d.?emploi|devenir|salaire (d.un |d.une )?(avocat|juriste|notaire)"],
  ["hors_sujet", "Hors sujet ou à ne pas vendre", "murir|noyau|recette|manger|toast|medecin|(tele)?consultation medicale|teleconsultation|sans consultation|demenagement|amour|(prix|tarif|montant) (d.une |de l.|des )?amendes?|culotte|piege|film|livre"],
].map(([id, nom, mots]) => ({ id, nom, test: rx(mots) }));

export const OFFRES = [
  ["professionnel", "avocate?s?|juristes?|notaires?|huissiers?|commissaires? de justice|cabinets? (d.?avocats?|de conseil|juridique|comptable|rh)|consultants?|consultation (juridique|avocat)|conseil juridique|agences?|experts?|specialistes?|conseillers?|accompagnement"],
  ["formation", "formations?|formateur|cours|certification|e.learning|habilitation"],
  ["simulateur", "calcul\\w*|simulat\\w*|baremes?"],
  ["logiciel", "logiciels?|applications?|appli|saas|outils?|plateforme"],
  ["document", "modeles?|lettres?|courriers?|exemples?|exemplaires?|formulaires?|cerfa|pdf|word|excel|attestations?|rediger|redaction|imprimer"],
  ["prestation", "prix|tarifs?|couts?|devis|acheter|achat|pas cher"],
  ["demarche", "comment|procedures?|recours|contest\\w*|delais?|demarches?|demandes?|demander|que faire|saisir|plainte|litiges?|etapes?|preavis|refus\\w*|faire|obtenir|declarer|en ligne"],
].map(([id, mots]) => ({ id, test: rx(mots) }));

/** Mots de liaison ou trop larges : ils ne forment pas un thème à eux seuls. */
const TROP_LARGES = new Set(["comment", "quoi", "acheter", "droit", "contrat", "prix"]);

/** Droit : thèmes reconnus quand le mot-clé ne contient aucune notion du référentiel. */
export const THEMES_DROIT = [
  ["Rupture conventionnelle", "ruptures? conventionnelles?"], ["Licenciement", "licenci\\w*"], ["Démission", "demission\\w*"],
  ["Prud'hommes", "prud.?hom\\w*"], ["Harcèlement", "harcel\\w*"], ["Congés", "conges?"], ["Chômage", "chomage"], ["Retraite", "retraites?"],
  ["Paie", "bulletins? de (paie|salaire)|fiches? de paie|brut.*net|net.*brut|solde de tout compte"], ["Contrat de travail", "contrats? de travail|cdd|cdi"],
  ["Divorce et pension", "divorce\\w*|pension alimentaire|garde alternee"], ["Succession", "succession|testament|heritage"],
  ["Bail et logement", "bail|baux|loyers?|locataires?|quittances?|expulsion"], ["Amendes", "amendes?"], ["Plainte", "plaintes?"],
  ["Création d'entreprise", "creation (d.?)?entreprise|sasu|auto.?entrepreneurs?|micro.?entreprise"], ["Titre de séjour", "titres? de sejour|naturalisation"],
  ["Droit du travail", "droit du travail|code du travail"],
].map(([nom, mots]) => ({ nom, test: rx(mots), mots }));

const cleTheme = (t) => plat(t).replace(/\([^)]*\)/g, " ").split(/[^a-z0-9]+/).filter(Boolean).map((m) => m.replace(/s$/, "")).join(" ");

function themeDe(r, q) {
  const reconnu = r.secteur === "Droit" ? THEMES_DROIT.find((t) => t.test.test(q))?.nom || null : null;
  if (!r.theme || TROP_LARGES.has(plat(r.theme))) return reconnu;
  // « avocat droit du travail » désigne une offre et un thème : on garde le thème.
  return (OFFRES[0].test.test(plat(r.theme)) && reconnu) || r.theme;
}

/** Offre d'un mot-clé : les mots du thème lui-même ne comptent pas (« Courrier picard » n'est pas une demande de courrier type). */
export function classer(r, theme) {
  const q = plat(r.keyword);
  const exclu = EXCLUS.find((e) => e.test.test(q));
  if (exclu) return { exclu: exclu.id };
  if (r.intent === "navigationnel") return { exclu: "marque" };
  const mots = new Set(cleTheme(theme).split(" "));
  const reste = q.split(/[^a-z0-9']+/).filter((m) => m && !mots.has(m.replace(/s$/, ""))).join(" ");
  const offre = OFFRES.find((o) => o.test.test(reste));
  if (offre) return { offre: offre.id };
  // Sans mot d'achat : retenu seulement si des annonceurs se disputent déjà le mot (concurrence moyenne ou forte).
  if (r.concurrence >= 34) return { offre: "large" };
  return { info: true };
}

/**
 * Google donne le même volume à toutes les variantes proches (ordre des mots, pluriel, faute) : les additionner
 * gonflerait la demande. Une seule recherche = mêmes volume, prix, enchères et courbe sur douze mois,
 * ou même volume et mêmes mots (sans les petits mots, au radical près : « avocats en droit… », « avocate droit… »).
 */
const PETITS = new Set("a au aux ce ces comment d de des du elle en est et il l la le les ma mes mon on ou par pour qu que quel quelle sa ses son sur un une".split(" "));
const radicaux = (q) => [...new Set(q.split(/[^a-z0-9]+/).filter((m) => m && !PETITS.has(m)).map((m) => m.slice(0, 6)))].sort().join(" ");

export function sansVariantes(lignes) {
  const vues = new Set(), groupes = new Map();
  for (const r of lignes) {
    const base = `${r.secteur}|${r.location_code}|`, q = plat(r.keyword);
    if (vues.has(base + q)) continue; // déjà vu dans une collecte plus récente
    vues.add(base + q);
    const cles = [`${base}m|${r.volume}|${radicaux(q)}`];
    if (r.serie) cles.push(`${base}s|${[r.volume, r.cpc, r.enchere_basse, r.enchere_haute, r.serie].join("|")}`);
    const g = cles.map((c) => groupes.get(c)).find(Boolean) || { ...r, variantes: 0, formes: [] };
    for (const c of cles) if (!groupes.has(c)) groupes.set(c, g);
    g.variantes += 1;
    g.formes.push(r.keyword);
    if (g.variantes > 1) {
      if (r.keyword.length < g.keyword.length) g.keyword = r.keyword;
      if (!g.theme && r.theme) g.theme = r.theme;
    }
  }
  return [...new Set(groupes.values())];
}

const somme = (l, f) => l.reduce((a, x) => a + (f(x) || 0), 0);
const pondere = (l, f) => { const c = l.filter((x) => f(x) > 0); return c.length ? somme(c, (x) => f(x) * x.volume) / somme(c, (x) => x.volume) : null; };

export function opportunites(lignes) {
  const uniques = sansVariantes(lignes), groupes = new Map(), exclus = new Map(EXCLUS.map((e) => [e.id, { id: e.id, nom: e.nom, lignes: [] }]));
  const info = [];
  for (const r of uniques) {
    const theme = themeDe(r, plat(r.keyword));
    if (!theme) continue;
    const c = classer(r, theme);
    if (c.exclu) exclus.get(c.exclu).lignes.push({ ...r, theme });
    else if (c.info) info.push(r);
    else {
      const id = [r.secteur, r.location_code, cleTheme(theme), c.offre].join("|");
      if (!groupes.has(id)) groupes.set(id, { id, secteur: r.secteur, location_code: r.location_code, theme, offre: c.offre, lignes: [] });
      groupes.get(id).lignes.push(r);
    }
  }
  const parVolume = (a, b) => b.volume - a.volume;
  const liste = [...groupes.values()].map(({ lignes: l, ...g }) => {
    const mois = new Map();
    for (const r of l) for (const p of (r.serie || "").split(" ").filter(Boolean)) {
      const [m, v] = p.split(":");
      mois.set(m, (mois.get(m) || 0) + Number(v));
    }
    return { ...g, volume: somme(l, (r) => r.volume), cpc: pondere(l, (r) => r.cpc), enchere_basse: pondere(l, (r) => r.enchere_basse),
      enchere_haute: pondere(l, (r) => r.enchere_haute), concurrence: l.some((r) => r.concurrence !== null) ? Math.round(somme(l, (r) => r.concurrence) / l.filter((r) => r.concurrence !== null).length) : null,
      nb: l.length, mois: [...mois].sort().map(([ym, volume]) => ({ ym, volume })),
      mots: l.sort(parVolume).slice(0, 100).map(({ keyword, volume, cpc, enchere_basse, enchere_haute, concurrence, variantes }) => ({ keyword, volume, cpc, enchere_basse, enchere_haute, concurrence, variantes })) };
  }).filter((o) => o.volume >= 50).sort(parVolume);
  return { opportunites: liste,
    exclus: [...exclus.values()].map((e) => ({ id: e.id, nom: e.nom, volume: somme(e.lignes, (r) => r.volume), nb: e.lignes.length,
      exemples: e.lignes.sort(parVolume).slice(0, 80).map((r) => ({ keyword: r.keyword, volume: r.volume, theme: r.theme, secteur: r.secteur })) })),
    info: { nb: info.length, volume: somme(info, (r) => r.volume) } };
}

/** Une ligne par mot-clé payant (CPC connu), collecte la plus récente d'abord ; les mots sans thème reconnaissable restent en base. */
export function sql(t) {
  const q = (c) => `REGEXP_REPLACE(REPLACE(NORMALIZE(LOWER(${c}), NFD), '’', "'"), r'\\pM', '')`;
  return `WITH kn AS (
      SELECT kn.run_id, kn.keyword_norm, n.libelle_notion FROM ${t("keyword_notions")} kn JOIN ${t("notions")} n USING (run_id, notion_id)
      WHERE kn.contains_seed QUALIFY ROW_NUMBER() OVER (PARTITION BY kn.run_id, kn.keyword_norm ORDER BY LENGTH(n.seed) DESC, n.libelle_notion) = 1),
    a AS (
      SELECT IFNULL(r.secteur, 'Droit') AS secteur, r.location_code, r.collected_at, k.keyword, k.keyword_norm, k.search_volume AS volume, k.cpc,
        k.ads_competition_index AS concurrence, k.intent, v.low_top_of_page_bid AS enchere_basse, v.high_top_of_page_bid AS enchere_haute,
        ARRAY_TO_STRING(ARRAY(SELECT CONCAT(FORMAT_DATE('%Y-%m', m.month), ':', m.search_volume) FROM UNNEST(v.monthly_searches) m
          WHERE m.search_volume IS NOT NULL ORDER BY m.month), ' ') AS serie, kn.libelle_notion AS theme
      FROM ${t("keywords")} k JOIN ${t("runs")} r USING (run_id) LEFT JOIN kn USING (run_id, keyword_norm)
      LEFT JOIN ${t("ads_volumes")} v ON v.run_id = k.run_id AND v.keyword_norm = k.keyword_norm AND v.location_code = r.location_code
      WHERE k.search_volume > 0 AND k.cpc > 0),
    m AS (
      SELECT IFNULL(r.secteur, 'Droit'), r.location_code, r.collected_at, k.keyword, k.keyword_norm, k.search_volume, k.cpc,
        CAST(ROUND(100 * k.competition) AS INT64), k.intent, CAST(NULL AS FLOAT64), CAST(NULL AS FLOAT64), CAST(NULL AS STRING),
        IF(STRPOS(${q("k.keyword")}, ${q("k.seed")}) > 0, k.seed, NULL)
      FROM ${t("keywords", "keyword_360")} k JOIN ${t("runs", "keyword_360")} r USING (run_key) WHERE k.search_volume > 0 AND k.cpc > 0),
    x AS (SELECT *, 1 AS rang FROM a UNION ALL SELECT *, 2 FROM m)
  SELECT secteur, location_code, keyword, volume, cpc, concurrence, intent, enchere_basse, enchere_haute, serie, theme FROM x
  WHERE theme IS NOT NULL OR (secteur = 'Droit' AND REGEXP_CONTAINS(${q("keyword")}, @themes))
  QUALIFY ROW_NUMBER() OVER (PARTITION BY keyword_norm, secteur, location_code ORDER BY rang, collected_at DESC) = 1
  ORDER BY volume DESC, keyword`;
}
export const motsThemes = () => `\\b(${THEMES_DROIT.map((t) => t.mots).join("|")})\\b`;
