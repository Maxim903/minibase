// Onglet « Opportunités » : ce qui peut se vendre d'après toutes les collectes, et la stratégie Google Ads qui va avec.
// Calculs et textes : economie.js. Données : /api/data?view=opportunites. Aucun appel payant.
"use strict";

const oppState = { d: null, loadedAt: 0, loading: null, secteur: "", offre: "", tri: "resultat", id: null, montrees: 12, retires: new Map() };
const CLE_HYP = "vantedge-hypotheses";
const nb1 = (n) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: n < 10 ? 1 : 0 }).format(n);
const pc = (n) => `${new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 }).format(n * 100)} %`;
const paysDe = (code) => (code === 2250 ? "France" : lieuxState.noms?.get(code) || `pays ${code}`);
const ETATS = { oui: ["success", "À régler"], "plus tard": ["running", "Plus tard"], non: ["cancelled", "Non"] };

/* Hypothèses : gardées dans ce navigateur, une série par opportunité modifiée. */
function lireHyp() { try { return JSON.parse(localStorage.getItem(CLE_HYP)) || {}; } catch { return {}; } }
function hypDe(o) { return { ...HYP_COMMUNES, ...OFFRES_VENTE[o.offre].hyp, ...lireHyp()[o.id] }; }
function garderHyp(id, h) {
  const tout = lireHyp();
  if (h) tout[id] = h; else delete tout[id];
  try { localStorage.setItem(CLE_HYP, JSON.stringify(tout)); } catch { /* navigation privée : les valeurs valent pour cette page */ }
}

/** Opportunité sans les mots-clés décochés : volume et prix du clic sont recalculés. */
function ajustee(o) {
  const retires = oppState.retires.get(o.id);
  if (!retires?.size) return o;
  const mots = o.mots.filter((m) => !retires.has(m.keyword)), otes = o.mots.filter((m) => retires.has(m.keyword));
  const volume = Math.max(0, o.volume - otes.reduce((a, m) => a + m.volume, 0));
  const cout = o.cpc * o.volume - otes.reduce((a, m) => a + m.cpc * m.volume, 0);
  return { ...o, mots, volume, nb: o.nb - otes.length, cpc: volume ? Math.max(0.01, cout / volume) : o.cpc };
}
const bilanDe = (o) => { const a = ajustee(o); return calculer(a, hypDe(a)); };
const texteTableau = (colonnes, lignes, classe = "") => el("div", { class: "table-wrap" }, el("table", { class: `result-table ${classe}` },
  el("thead", {}, el("tr", {}, colonnes.map(([t, n]) => el("th", { scope: "col", class: n ? "num" : null, text: t })))),
  el("tbody", {}, lignes.map((l) => el("tr", {}, l.map((c, i) => (c instanceof Node && c.tagName === "TD" ? c : el("td", { class: colonnes[i][1] ? "num" : null }, c))))))));

/* Vue d'ensemble ------------------------------------------------------------------------------- */
const TRIS = {
  resultat: ["Résultat estimé par mois", (o) => bilanDe(o).resultat, (v) => EUR(v, 0)],
  ratio: ["Valeur d'un acheteur ÷ coût d'acquisition", (o) => bilanDe(o).ratio, (v) => `${nb1(v)} pour 1`],
  volume: ["Recherches par mois", (o) => ajustee(o).volume, num],
};

function visibles() {
  return oppState.d.opportunites.filter((o) => (!oppState.secteur || o.secteur === oppState.secteur) && (!oppState.offre || o.offre === oppState.offre))
    .map((o) => [o, TRIS[oppState.tri][1](o)]).sort((a, b) => b[1] - a[1]).map(([o]) => o);
}

function choixListe(label, valeur, options, change) {
  const s = el("select", {}, options.map(([v, t]) => el("option", { value: v, text: t })));
  s.value = valeur;
  s.addEventListener("change", () => change(s.value));
  return el("label", { class: "run-picker" }, label, s);
}

function classement(liste) {
  const [titre, valeur, fmt] = TRIS[oppState.tri];
  const montrees = liste.slice(0, oppState.montrees);
  const barres = hbars(montrees, {
    label: (o) => o.theme, value: (o) => Math.abs(valeur(o)), fmt: (v) => fmt(v),
    sub: (o) => { const r = bilanDe(o); return `${OFFRES_VENTE[o.offre].nom} · ${num(ajustee(o).volume)} recherches/mois · ${verdict(r.ratio, r.ventes)[1].toLowerCase()}`; },
    tipLines: (o) => { const r = bilanDe(o); return [o.theme, `${num(ajustee(o).volume)} recherches/mois`, `Clic : ${EUR(r.cpc)} · acquisition : ${EUR(r.cac)}`, `Valeur d'un acheteur : ${EUR(r.ltv)}`, `Résultat estimé : ${EUR(r.resultat, 0)} par mois`]; },
    onPick: (o) => { oppState.id = o.id; dessiner(); $("opp-fiche").scrollIntoView({ block: "start" }); $("opp-fiche").focus({ preventScroll: true }); }, picked: (o) => o.id === oppState.id,
    empty: "Aucune opportunité avec ces filtres.",
  });
  barres.classList?.add("signees");
  montrees.forEach((o, i) => { if (valeur(o) < 0) { // perte : couleur et signe, jamais la couleur seule
    const li = barres.children[i];
    li.querySelector(".hbar-fill").classList.add("negatif");
    li.querySelector(".hbar-value").textContent = fmt(valeur(o));
  } });
  const plus = liste.length > montrees.length ? el("button", { type: "button", class: "secondary more", text: `Afficher plus (${num(liste.length - montrees.length)})`, onclick: () => { oppState.montrees += 20; dessiner(); } }) : null;
  return panel(titre, el("div", {}, barres, plus), true);
}

/** Phrases tirées des chiffres, pas des opinions. */
function constats(d, liste) {
  const parOffre = new Map();
  for (const o of liste) parOffre.set(o.offre, (parOffre.get(o.offre) || 0) + o.volume);
  const total = liste.reduce((a, o) => a + o.volume, 0), [offre, v] = [...parOffre].sort((a, b) => b[1] - a[1])[0] || [];
  const cher = [...liste].filter((o) => o.volume >= 500).sort((a, b) => b.cpc - a.cpc)[0];
  const perdants = liste.filter((o) => bilanDe(o).ratio < 1).length;
  const petits = liste.filter((o) => ["document", "simulateur"].includes(o.offre)), pertePetits = petits.filter((o) => bilanDe(o).ratio < 1).length;
  const ecarte = d.exclus.reduce((a, e) => a + e.volume, 0) + d.info.volume, tout = ecarte + d.opportunites.reduce((a, o) => a + o.volume, 0);
  return el("ul", {}, [
    `${pc(ecarte / tout)} des recherches payantes étudiées ne se vendent pas : sites publics, demandes gratuites, définitions ou simple information.`,
    offre ? `L'offre la plus recherchée est « ${OFFRES_VENTE[offre].nom.toLowerCase()} » : ${pc(v / total)} des recherches retenues.` : null,
    cher ? `Le clic le plus cher concerne « ${cher.theme} » (${OFFRES_VENTE[cher.offre].nom.toLowerCase()}) : ${EUR(cher.cpc * HYP_COMMUNES.change)} en moyenne. Des annonceurs y gagnent déjà de l'argent, ou espèrent en gagner.` : null,
    `Avec les hypothèses actuelles, ${num(perdants)} opportunités sur ${num(liste.length)} perdent de l'argent en publicité.`,
    petits.length ? `Les produits à petit prix (documents, simulateurs) sont les plus fragiles : ${num(pertePetits)} sur ${num(petits.length)} ne couvrent pas leurs clics. Vendez-les en pack, ou servez-vous-en pour amener vers un service.` : null,
  ].filter(Boolean).map((t) => el("li", { text: t })));
}

/* Fiche d'une opportunité ------------------------------------------------------------------------- */
function sensibilite(o, h) {
  const prix = [0.5, 0.75, 1, 1.5, 2], conv = [0.4, 0.7, 1, 1.5, 2];
  return texteTableau([["Prix HT ↓  Conversion →"], ...conv.map((c) => [`${nb1(h.contact * c)} %`, true])],
    prix.map((p) => [EUR(h.prix * p), ...conv.map((c) => { const r = calculer(o, { ...h, prix: h.prix * p, contact: Math.min(100, h.contact * c) }).ratio; return el("td", { class: `num ${verdict(r)[0]}${p === 1 && c === 1 ? " ici" : ""}`, text: nb1(r) }); })]), "sensible");
}

function motsCles(o) {
  const retires = oppState.retires.get(o.id) || new Set();
  return texteTableau([["Garder"], ["Mot-clé"], ["Recherches/mois", true], ["Prix du clic", true], ["Haut de page : enchère basse à haute", true], ["Concurrence /100", true]], o.mots.map((m) => {
    const c = el("input", { type: "checkbox", checked: !retires.has(m.keyword), "aria-label": `Garder « ${m.keyword} »` });
    c.addEventListener("change", () => {
      const s = oppState.retires.get(o.id) || new Set();
      c.checked ? s.delete(m.keyword) : s.add(m.keyword);
      if (s.size >= o.mots.length) { s.delete(m.keyword); c.checked = true; return; } // il en faut au moins un
      oppState.retires.set(o.id, s);
      dessiner();
      [...document.querySelectorAll("#opp-mots input")].find((x) => x.getAttribute("aria-label") === c.getAttribute("aria-label"))?.focus({ preventScroll: true });
    });
    return [c, m.variantes > 1 ? el("span", {}, m.keyword, el("small", { class: "muted", text: ` et ${m.variantes - 1} variante${m.variantes > 2 ? "s" : ""}` })) : m.keyword,
      num(m.volume), usd(m.cpc), m.enchere_basse ? `${usd(m.enchere_basse)} à ${usd(m.enchere_haute)}` : "–", m.concurrence ?? "–"];
  }));
}

function exporter(o, h) {
  const a = ajustee(o), r = calculer(a, h), campagne = OFFRES_VENTE[o.offre].nom, max = Math.min(r.clicMax, Math.max(r.clicCible, r.cpc)).toFixed(2);
  const exclus = oppState.d.exclus.flatMap((e) => e.exemples).filter((e) => e.secteur === o.secteur && e.theme === o.theme);
  telecharger(`google-ads-${sansAccents(o.theme).replace(/[^a-z0-9]+/g, "-")}-${o.offre}.csv`, [["Campagne", "Groupe d'annonces", "Mot-clé", "Type", "CPC max (EUR)", "Recherches/mois"],
    ...a.mots.map((m, i) => [campagne, o.theme, m.keyword, i < 10 ? "Exact" : "Expression", max, m.volume]),
    ...exclus.map((e) => [campagne, o.theme, e.keyword, "À exclure (exact)", "", e.volume])]);
}

function fiche(brute) {
  const o = ajustee(brute), h = hypDe(o), r = calculer(o, h), offre = OFFRES_VENTE[o.offre], [classe, mention] = verdict(r.ratio, r.ventes), pays = paysDe(o.location_code);
  const entrees = CHAMPS_HYP.filter(([k]) => k !== "vente" || offre.hyp.vente < 100).map(([k, label, min, max, step]) => {
    const i = el("input", { id: `hyp-${k}`, type: "number", min, max, step: "any", value: h[k], required: true, inputmode: "decimal", "data-pas": step });
    i.addEventListener("change", () => {
      if (!i.reportValidity()) return;
      garderHyp(o.id, { ...h, [k]: Number(i.value) });
      dessiner();
      $(`hyp-${k}`)?.focus({ preventScroll: true });
    });
    return el("div", {}, el("label", { for: `hyp-${k}`, text: label }), i);
  });
  const etapes = [["Recherches", o.volume], ["Affichages obtenus", o.volume * h.part / 100], ["Clics", r.clics], [offre.hyp.vente < 100 ? "Demandes" : "Commandes", r.contacts], ...(offre.hyp.vente < 100 ? [["Ventes", r.ventes]] : [])];
  const sommet = o.mois.length > 2 ? [...brute.mois].sort((a, b) => b.volume - a.volume)[0] : null;
  return el("section", { class: "opp-fiche", id: "opp-fiche", tabindex: "-1", "aria-labelledby": "opp-fiche-titre" },
    el("h3", { id: "opp-fiche-titre" }, `${o.theme} : ${offre.nom.toLowerCase()}`, el("span", { class: `stamp ${classe}`, text: mention })),
    el("p", { class: "opp-sous", text: `${o.secteur}, internautes en ${pays} · ${num(o.nb)} recherches différentes · ${offre.type}` }),
    kpiList([
      ["Coût d'acquisition (CAC)", EUR(r.cac), "publicité pour une vente"],
      ["Valeur d'un acheteur (LTV)", EUR(r.ltv), "marge sur tous ses achats"],
      ["LTV ÷ CAC", nb1(r.ratio), "viser 3 ou plus"],
      ["Taux de conversion", pc(r.taux), "des clics finissent en vente"],
      ["Budget par mois", EUR(r.budget, 0), `${num(Math.round(r.clics))} clics à ${EUR(r.cpc)}`],
      ["Résultat par mois", EUR(r.resultat, 0), "marge totale moins publicité"],
    ]),
    el("div", { class: "panels" },
      panel("Vos hypothèses", el("div", {}, el("p", { class: "section-note", text: "Ces valeurs de départ sont des estimations, pas des mesures. Changez-les : tout se recalcule, et vos valeurs restent dans ce navigateur." }),
        el("div", { class: "opp-hyp" }, entrees),
        lireHyp()[o.id] ? el("button", { type: "button", class: "secondary more", text: "Revenir aux valeurs de départ", onclick: () => { garderHyp(o.id, null); dessiner(); } }) : null), true),
      panel("Ce que l'internaute veut, ce qu'on peut vendre", el("dl", { class: "opp-qualite" }, [["Ce qu'il cherche", offre.cherche], ["Ce qu'on peut proposer", offre.vendre], ["Ce qui le retient", offre.frein]].map(([t, x]) => el("div", {}, el("dt", { text: t }), el("dd", { text: x }))))),
      panel("De la recherche à la vente, par mois", hbars(etapes, { label: (e) => e[0], value: (e) => e[1], fmt: nb1 })),
      panel("Trois scénarios", el("div", {}, texteTableau([[""], ...SCENARIOS.map(([n]) => [n, true])], [
        ["Conversion en vente", (x) => pc(x.taux)], ["Prix du clic", (x) => EUR(x.cpc)], ["Budget par mois", (x) => EUR(x.budget, 0)], ["Ventes par mois", (x) => nb1(x.ventes)],
        ["Coût d'acquisition", (x) => EUR(x.cac)], ["LTV ÷ CAC", (x) => nb1(x.ratio)], ["Résultat par mois", (x) => EUR(x.resultat, 0)],
      ].map(([t, f]) => [t, ...SCENARIOS.map(([, conv, clic]) => f(calculer(o, h, conv, clic)))])),
      el("p", { class: "result-note", text: "Prudent : conversion 40 % plus basse, clic 30 % plus cher. Ambitieux : conversion 40 % plus haute, clic 15 % moins cher." }))),
      panel("Prix et conversion : où devient-on rentable ?", el("div", {}, sensibilite(o, h),
        el("p", { class: "result-note", text: `Chaque case donne LTV ÷ CAC. Moins de 1 : chaque vente perd de l'argent. 3 ou plus : solide. La case encadrée est votre hypothèse. Prix de clic à ne pas dépasser : ${EUR(r.clicMax)}.` }))),
      panel("Saison des recherches", el("div", {}, sommet ? el("p", { class: "section-note", text: `Mois le plus fort : ${monthLabel(sommet.ym, true)}, ${num(sommet.volume)} recherches.` }) : null,
        lineChart(brute.mois, { value: (m) => m.volume, label: (m) => m.ym, tipLines: (m) => [monthLabel(m.ym, true), `${num(m.volume)} recherches`] })), true),
      panel("Mots-clés concernés", el("div", { id: "opp-mots" }, el("p", { class: "section-note", text: "Décochez un mot-clé qui ne correspond pas à votre offre : les chiffres se recalculent."
        + (o.offre === "professionnel" ? " Décochez aussi les noms de professionnels ou de cabinets : ce sont des personnes réelles, pas une demande générale." : "") }),
        el("div", { class: "lieux-scroll" }, motsCles(brute)),
        el("button", { type: "button", class: "secondary more", text: "Télécharger pour Google Ads (tableur)", onclick: () => exporter(brute, h) })), true),
      panel("Hypothèses à tester", el("div", {}, texteTableau([["Sujet"], ["Hypothèse"], ["Comment la tester"], ["On renonce ou on corrige si"]], hypotheses(o, h))), true),
      panel("Stratégie Google Ads, réglage par réglage", strategie(o, h, pays), true)));
}

function strategie(o, h, pays) {
  const a = annonces(o), test = clicsDeTest(h), r = calculer(o, h);
  return el("div", {},
    el("p", { class: "section-note", text: `Commencez petit : ${num(test)} clics, environ ${EUR(test * r.cpc)}, suffisent pour savoir si l'hypothèse de conversion tient.` }),
    ...reglages(o, h, pays).map(([titre, lignes], i) => el("details", { class: "opp-groupe", open: i < 2 }, el("summary", { text: titre }),
      texteTableau([["Réglage"], ["Choix"], ["Pourquoi"], ["Quand"]], lignes.map(([n, c, p, e]) => [n, c, p, el("span", { class: `stamp ${ETATS[e][0]}`, text: ETATS[e][1] })]), "opp-reglages"))),
    el("details", { class: "opp-groupe" }, el("summary", { text: "Textes d'annonce de départ" }),
      el("p", { class: "section-note", text: "Gardez seulement ce que votre offre tient vraiment. Titres de 30 caractères au plus, descriptions de 90." }),
      texteTableau([["Type"], ["Texte"], ["Caractères", true]], [...a.titres.map((t) => ["Titre", t, String(t.length)]), ...a.descriptions.map((t) => ["Description", t, String(t.length)])])),
    el("details", { class: "opp-groupe" }, el("summary", { text: "Plan sur 90 jours" }), texteTableau([["Période"], ["À faire"], ["Pour passer à la suite"]], [
      ["Semaine 0", "Page d'arrivée, mesure des conversions, consentement, mots-clés à exclure.", "Une conversion d'essai apparaît dans Google Ads."],
      ["Jours 1 à 30", `Expressions exactes, budget de ${EUR(r.budget / 30.4)} par jour, lecture des termes de recherche chaque semaine.`, `Au moins ${num(test)} clics et une première conversion.`],
      ["Jours 31 à 60", "Ajouter les expressions proches, comparer deux prix, corriger la page.", `Coût d'acquisition sous ${EUR(r.ltv)}.`],
      ["Jours 61 à 90", "Enchères sur les conversions si vous en avez 30 par mois. Sinon, regrouper des thèmes.", `Coût d'acquisition vers ${EUR(r.ltv / 3)}, puis hausse du budget de 20 % à la fois.`]])));
}

function limites(secteur) {
  const lien = (href, text) => el("a", { href, target: "_blank", rel: "noopener", text });
  return el("ul", {},
    el("li", { text: "Les recherches sont des moyennes mensuelles de Google, arrondies par paliers. Les variantes d'une même recherche ne sont comptées qu'une fois." }),
    el("li", { text: "Le prix du clic est une moyenne en dollars. Le vôtre dépendra de votre annonce, de votre page et de vos concurrents." }),
    el("li", {}, "Pour comparer : les annonceurs juridiques américains suivis par LocaliQ en 2026 obtiennent 5,55 % de conversion et 5,87 % de taux de clics. Une conversion y est un contact, pas une vente, et le marché diffère de la France. ", lien("https://localiq.com/blog/search-advertising-benchmarks/", "Source")),
    el("li", {}, "Google conseille de juger un CPA cible sur 30 jours et au moins 30 conversions. ", lien("https://support.google.com/google-ads/answer/6268632?hl=fr", "Aide Google Ads")),
    el("li", {}, "Google limite le remarketing et les listes de contacts sur les sujets sensibles. ", lien("https://support.google.com/adspolicy/answer/143465?hl=fr", "Règlement Google Ads")),
    secteur === "Droit" ? el("li", {}, "En France, la consultation juridique et la rédaction d'actes pour autrui, à titre habituel et payant, sont réservées aux professions autorisées (loi du 31 décembre 1971). La vente de modèles ou d'un accompagnement doit être vérifiée par un avocat avant lancement. ", lien("https://cnb.avocat.fr/medias/vademecum---l-exercice-du-droit-v6---2026-6af1de8ce28015.68390124.pdf", "Vade-mecum du CNB")) : null,
    secteur === "Droit" ? el("li", { text: "Un avocat qui fait de la publicité doit aussi respecter sa déontologie. À vérifier auprès de son ordre." }) : null);
}

function dessiner() {
  const d = oppState.d, liste = visibles(), box = $("opp-content");
  if (!d.opportunites.length) return box.replaceChildren(el("p", { class: "empty", text: "Aucune opportunité pour l'instant. Lancez une collecte famille A avec les étapes a1 à a5, puis chargez-la dans BigQuery." }));
  if (!liste.some((o) => o.id === oppState.id)) oppState.id = liste[0]?.id || null;
  const choisie = liste.find((o) => o.id === oppState.id);
  const secteurs = [...new Set(d.opportunites.map((o) => o.secteur))], offres = Object.keys(OFFRES_VENTE).filter((k) => d.opportunites.some((o) => o.offre === k));
  const change = (cle) => (v) => { oppState[cle] = v; oppState.montrees = 12; if (cle !== "tri") oppState.id = null; dessiner(); };
  const exclus = d.exclus.filter((e) => e.nb).sort((a, b) => b.volume - a.volume);
  box.replaceChildren(
    d.tronque ? el("p", { class: "banner", role: "alert", text: "Trop de mots-clés pour être tous lus : les moins recherchés manquent." }) : "",
    kpiList([
      ["Mots-clés collectés", num(d.totaux?.mots), `${num(d.totaux?.collectes)} collectes`],
      ["Opportunités", num(liste.length), "un thème et une offre"],
      ["Recherches à potentiel", num(liste.reduce((a, o) => a + o.volume, 0)), "par mois, sans les variantes"],
      ["À tester en premier", num(liste.filter((o) => { const r = bilanDe(o); return verdict(r.ratio, r.ventes)[0] === "success"; }).length), "LTV ≥ 3 fois le CAC, 1 vente par mois ou plus"],
      ["Dernière collecte", day(d.totaux?.derniere)],
    ]),
    el("div", { class: "opp-filtres" },
      choixListe("Secteur", oppState.secteur, [["", "Tous"], ...secteurs.map((s) => [s, s])], change("secteur")),
      choixListe("Offre", oppState.offre, [["", "Toutes"], ...offres.map((k) => [k, OFFRES_VENTE[k].nom])], change("offre")),
      choixListe("Classer par", oppState.tri, Object.entries(TRIS).map(([k, [t]]) => [k, t]), change("tri"))),
    el("div", { class: "panels" }, classement(liste), panel("Ce que disent vos données", constats(d, liste), true)),
    choisie ? fiche(choisie) : "",
    el("div", { class: "panels opp-fiche" },
      panel("Mots-clés à exclure de vos campagnes", el("div", {}, el("p", { class: "section-note", text: "Ces recherches sont dans vos collectes, mais elles n'achètent pas. Ajoutez-les aux mots-clés à exclure." }),
        texteTableau([["Raison"], ["Recherches/mois", true], ["Exemples"]], exclus.map((e) => [e.nom, num(e.volume), e.exemples.slice(0, 6).map((x) => x.keyword).join(", ")]))), true),
      panel("Sources et limites", limites(choisie?.secteur), true)));
}

async function loadOpportunites(force = false) {
  if (!force && oppState.d && Date.now() - oppState.loadedAt < 600000) return;
  if (oppState.loading) return oppState.loading;
  $("opp-status").textContent = "Lecture de toutes les collectes…";
  oppState.loading = (async () => {
    try {
      oppState.d = await api(`/api/data?view=opportunites${force ? "&refresh=1" : ""}`);
      oppState.loadedAt = Date.now();
      dessiner();
      $("opp-status").textContent = `Lu à ${new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })} ·`;
    } catch (err) {
      $("opp-status").textContent = "";
      $("opp-content").replaceChildren(el("p", { class: "banner", role: "alert", text: err.message }));
    } finally {
      oppState.loading = null;
    }
  })();
  return oppState.loading;
}
window.loadOpportunitesView = () => loadOpportunites();
$("opp-refresh").addEventListener("click", () => loadOpportunites(true));
