// Onglet « Radar » : partir des marchés où des annonceurs paient déjà, au lieu d'un mot choisi au hasard.
// Tri et note : console/lib/radar.js. Données : /api/data?view=radar. Lire l'onglet ne coûte rien.
"use strict";

const radState = { d: null, loadedAt: 0, loading: null, pays: 2250, liste: null, acces: "ouvert", tri: "note", id: null, conversion: 2, typeSite: "", tousSites: false, site: null, panier: {} };
const ACCES = {
  libre: ["success", "Accès libre"], verifier: ["running", "Conditions à remplir"],
  inconnu: ["cancelled", "Conditions à vérifier"], reglemente: ["failure", "Activité réglementée"],
};
const SIGNES = [
  ["demande", "Demande", "nombre de recherches par mois"],
  ["prix", "Prix payé", "ce que les annonceurs acceptent de payer par clic"],
  ["achat", "Besoin d'acheter", "part des recherches qui parlent d'achat, ou marché poussé par une obligation ou une urgence"],
  ["regularite", "Régularité", "les mois creux restent proches de la moyenne"],
  ["acces", "Accès", "ce qu'il faut pour avoir le droit de vendre"],
];
const TRIS_RADAR = {
  note: ["Note sur 100", (m) => m.note, (v) => `${v}`],
  volume: ["Recherches par mois", (m) => m.volume, num],
  cpc: ["Prix du clic", (m) => m.cpc * HYP_COMMUNES.change, (v) => EUR(v)],
};
const FILTRES_ACCES = [["ouvert", "Sans les activités réglementées"], ["libre", "Accès libre seulement"], ["", "Tous"]];
const PREMIERS = 60; // note à partir de laquelle un marché mérite d'être étudié

const VIDE = { lues: 0, distinctes: 0, marches: [], ecartes: [], isolees: { nb: 0, volume: 0, mots: [] } };
const paysChoisi = () => radState.d.pays.find((p) => p.location_code === radState.pays) || { ...VIDE, location_code: radState.pays };
const marchesVisibles = () => paysChoisi().marches.filter((m) => !radState.acces || (radState.acces === "libre" ? m.acces === "libre" : m.acces !== "reglemente"))
  .sort((a, b) => TRIS_RADAR[radState.tri][1](b) - TRIS_RADAR[radState.tri][1](a) || b.volume - a.volume);
/** Un marché reconnu, non réglementé, bien noté et vu à travers au moins trois recherches : pas une exception. */
const aEtudier = (m) => m.acces !== "reglemente" && !m.marche.startsWith("mot-") && m.note >= PREMIERS && m.nb >= 3;

const derniereDe = (code) => radState.d.dernieres.find((r) => r.location_code === code);

/** Ouvre un formulaire de l'onglet « Lancer et suivre », prérempli. Rien ne part sans confirmation. */
function preparer(action, valeurs = {}) {
  ouvrirAction(action);
  const form = document.querySelector(`form[data-action="${action}"]`);
  for (const [k, v] of Object.entries(valeurs)) if (form?.elements[k]) form.elements[k].value = v;
  // Formulaire déjà ouvert : la liste des pays doit suivre le code.
  const pays = valeurs.location && form?.querySelector(`option[data-code="${Number(valeurs.location)}"]`);
  if (pays && !pays.selected) { pays.selected = true; pays.closest("select").dispatchEvent(new Event("change")); }
}

/** Pays qui ont des données d'abord ; les autres mènent à une recherche à lancer. */
function choixPays() {
  const connus = radState.d.pays.map((p) => [p.location_code, `${paysDe(p.location_code)} (${num(p.marches.length)} marchés)`]), dedans = new Set(connus.map(([c]) => c));
  if (!dedans.has(2250)) connus.unshift([2250, "France"]);
  const autres = (radState.liste || []).filter((p) => !dedans.has(p.code) && p.code !== 2250);
  const option = ([v, t]) => el("option", { value: v, text: t });
  const s = el("select", { id: "rad-pays" }, el("optgroup", { label: "Déjà collectés" }, connus.map(option)),
    autres.length ? el("optgroup", { label: "Pas encore de données" }, autres.map((p) => option([p.code, p.fr]))) : null);
  s.value = String(radState.pays);
  s.addEventListener("change", () => { radState.pays = Number(s.value); radState.id = null; radState.site = null; radState.typeSite = ""; dessinerRadar(); $("rad-pays").focus({ preventScroll: true }); });
  return el("label", { class: "run-picker" }, "Pays", s);
}

function constatsRadar(d, liste) {
  const premiers = liste.filter(aEtudier).sort((a, b) => b.note - a.note).slice(0, 3), regl = d.marches.filter((m) => m.acces === "reglemente");
  const total = d.marches.reduce((a, m) => a + m.volume, 0), fragiles = liste.filter((m) => m.nb < 3).length;
  return el("ul", {}, [
    premiers.length ? `À étudier en premier : ${premiers.map((m) => `« ${m.nom} »`).join(", ")}.` : "Aucun marché ouvert ne dépasse 60 sur 100 avec ces filtres.",
    regl.length ? `${pc(regl.reduce((a, m) => a + m.volume, 0) / total)} de la demande trouvée concerne des activités réglementées (${regl.map((m) => m.nom.toLowerCase()).join(", ")}). Elles paraissent attirantes, mais on ne peut pas y vendre sans autorisation.` : null,
    fragiles ? `${num(fragiles)} marché${fragiles > 1 ? "s reposent" : " repose"} sur une ou deux recherches seulement : à confirmer avant d'y croire.` : null,
    derniereDe(d.location_code) ? `${num(d.lues)} recherches reçues ne font que ${num(d.distinctes)} recherches différentes : Google donne le même chiffre à toutes les variantes, et elles ne comptent qu'une fois.` : "Ces marchés viennent seulement de vos anciennes collectes, donc surtout du droit et du travail. Une recherche sans mot de départ montrera les autres secteurs.",
  ].filter(Boolean).map((t) => el("li", { text: t })));
}

/* Sites d'un marché --------------------------------------------------------------------------- */
const TYPES_SITE = { boutique: "Boutique", service: "Entreprise de service", inconnu: "À préciser", annuaire: "Comparateur ou annuaire", plateforme: "Grande plateforme", media: "Média ou information", public: "Site public" };
const nomSimple = (t) => sansAccents(t).replace(/[^a-z0-9]+/g, " ").trim();
const sitesDe = (m) => radState.d.sites.find((s) => s.location_code === m.location_code && nomSimple(s.marche) === nomSimple(m.nom));

function lienSite(s) {
  if (!/^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(s.domaine || "")) return el("span", { text: s.site });
  return el("a", { href: `https://${s.domaine}`, target: "_blank", rel: "noopener noreferrer", text: s.site });
}

/** Recherches les plus chères du marché, dans la limite du champ du formulaire. */
function recherchesDe(m) {
  const garde = [];
  for (const x of m.mots.slice(0, 50)) if ([...garde, x.keyword].join(" ; ").length <= 1400) garde.push(x.keyword);
  return garde.join(" ; ");
}

function panneauSites(m) {
  const c = sitesDe(m), lancer = (texte) => el("button", { type: "button", class: "secondary more", text: texte, onclick: () => preparer("radar_sites", { marche: m.nom, recherches: recherchesDe(m), location: m.location_code }) });
  if (!c) return panel("Sites et boutiques de ce marché", el("div", {},
    el("p", { text: "Pas encore de liste pour ce marché. La console peut chercher quels sites apparaissent dans Google sur ces recherches, lesquels paient une annonce et lesquels montrent un prix. Comptez environ 0,05 $." }), lancer("Préparer la liste des sites")), true);
  const types = Object.keys(TYPES_SITE).filter((k) => c.liste.some((s) => s.type === k)), choisis = c.liste.filter((s) => !radState.typeSite || (radState.typeSite === "modele" ? s.modele : s.type === radState.typeSite));
  const montres = radState.tousSites ? choisis : choisis.slice(0, 25), pubs = c.liste.filter((s) => s.publicite).length, modeles = c.liste.filter((s) => s.modele);
  return panel("Sites et boutiques de ce marché", el("div", { id: "rad-sites" },
    el("p", { class: "section-note", text: `${num(c.liste.length)} sites vus le ${day(c.collected_at)} sur ${num(c.recherches)} recherches, avec ${num(c.pages)} premières pages de Google lues. ${pubs ? `${num(pubs)} payaient une annonce à ce moment.` : "Aucune annonce vue à ce moment : elles varient selon l'heure et le lieu."}` }),
    modeles.length ? el("p", {}, el("strong", { text: "À lire en premier : " }), modeles.slice(0, 5).flatMap((s, i) => [i ? ", " : "", lienSite(s)]), ". Ils vendent eux-mêmes, et paient une annonce ou montrent leurs prix.") : null,
    el("div", { class: "opp-filtres" }, choixListe("Type de site", radState.typeSite, [["", "Tous"], ...(modeles.length ? [["modele", "À lire en premier"]] : []), ...types.map((k) => [k, TYPES_SITE[k]])], (v) => { radState.typeSite = v; radState.tousSites = false; dessinerRadar(); document.querySelector("#rad-sites select")?.focus({ preventScroll: true }); })),
    texteTableau([["Site"], ["Type"], ["Présence", true], ["Annonce ou prix vu"], ["Prix d'entrée", true], ["Ventes/mois, hypothèse", true], [""]], montres.map((s) => [
      el("span", {}, lienSite(s), s.titre ? el("small", { class: "rad-titre", text: s.titre }) : null), TYPES_SITE[s.type],
      el("span", { title: s.exemples, text: `${num(s.presence)} / ${num(c.recherches)}` }),
      [s.publicite ? "Annonce" : null, s.prix ? `Prix : ${s.prix}` : s.boutique ? "Produit affiché" : null].filter(Boolean).join(" · ") || "–",
      ...(() => { const o = etudeDe(m, s); return o ? [prixTexte(o.repere), fourchette(ventesDe(o))] : ["–", "–"]; })(),
      s.domaine ? el("button", { type: "button", class: "row-button", "aria-label": `Voir ${s.site}`, "aria-pressed": String(radState.site === s.domaine), text: "Voir", onclick: () => ouvrirSite(s.domaine) }) : ""])),
    el("div", { class: "opp-filtres" },
      aEtudierSites(m, choisis).length ? el("button", { type: "button", class: "secondary more", text: `Étudier l'offre de ${num(aEtudierSites(m, choisis).length)} sites (environ ${usd(aEtudierSites(m, choisis).length * COUT_ETUDE)})`, onclick: () => preparer("radar_offres", { sites: aEtudierSites(m, choisis).join(" ; "), location: m.location_code }) }) : null,
      choisis.length > montres.length ? el("button", { type: "button", class: "secondary more", text: `Afficher tout (${num(choisis.length)})`, onclick: () => { radState.tousSites = true; dessinerRadar(); } }) : null,
      el("button", { type: "button", class: "secondary more", text: "Télécharger la liste (tableur)", onclick: () => telecharger(`sites-${nomSimple(m.nom).replace(/ /g, "-")}.csv`, [
        ["Site", "Adresse", "Type", "Titre", "Recherches où il apparaît", "Recherches", "Annonce", "Prix vu", "Visites/mois sur ces recherches", "Visites/mois du site", "Prix d'entrée", "Ventes/mois, hypothèse basse", "Ventes/mois, hypothèse haute"],
        ...choisis.map((s) => [s.site, s.domaine ? `https://${s.domaine}` : "", TYPES_SITE[s.type], s.titre, s.presence, s.exemples, s.publicite ? "oui" : "non", s.prix, s.trafic === null ? "" : Math.round(s.trafic), ...(() => { const o = etudeDe(m, s), v = o && ventesDe(o); return o ? [Math.round(o.trafic.total), o.repere ? prixTexte(o.repere) : "", v.bas, v.haut] : ["", "", "", ""]; })()])]) }),
      lancer("Refaire la liste")),
    el("p", { class: "result-note", text: "« Voir » ouvre les mots-clés du site, son offre et ses prix. Le prix d'entrée et les ventes n'apparaissent qu'après l'étude du site. Le type est déduit du nom et du titre : ouvrez le site pour vérifier. La liste ne montre ni les ventes, ni les boutiques absentes de Google." })), true);
}

/* Étude d'un site : mots-clés, offre, prix, ventes estimées --------------------------------------- */
const COUT_ETUDE = 0.03, SYMBOLES = { EUR: "€", GBP: "£", USD: "$", CHF: "CHF" };
const etudeDe = (m, s) => (radState.d.offres || []).find((o) => o.location_code === m.location_code && o.site === (s.domaine ?? s));
const argent = (v, devise) => `${v.toLocaleString("fr-FR", { minimumFractionDigits: v % 1 && v < 1000 ? 2 : 0, maximumFractionDigits: v < 1000 ? 2 : 0 })} ${SYMBOLES[devise] || devise}`;
const prixTexte = (r) => (r ? `${argent(r.montant, r.devise)}${r.taxe ? ` ${r.taxe}` : ""}${r.periode ? ` / ${r.periode}` : ""}` : "Non affiché");

/** Ventes supposées : visites proches d'un achat × clics qui achètent, de la moitié au double de l'hypothèse. */
function ventesDe(o) {
  const taux = radState.conversion / 100, saisi = radState.panier[o.site], montant = saisi ?? o.repere?.montant ?? null, v = (k) => o.trafic.achat * Math.min(1, taux * k);
  return { bas: Math.round(v(0.5)), milieu: Math.round(v(1)), haut: Math.round(v(2)), montant, devise: o.repere?.devise || "EUR", saisi: saisi !== undefined };
}
const fourchette = (v) => (v.haut < 1 ? "moins de 1" : v.bas === v.haut ? num(v.haut) : `${num(v.bas)} à ${num(v.haut)}`);
const caTexte = (v) => (v.montant === null ? "Prix inconnu" : `${argent(Math.round(v.bas * v.montant), v.devise)} à ${argent(Math.round(v.haut * v.montant), v.devise)}`);

/** Vendeurs de la liste pas encore étudiés, les mieux placés d'abord. */
const aEtudierSites = (m, liste) => liste.filter((s) => s.domaine && ["boutique", "service", "inconnu"].includes(s.type) && !etudeDe(m, s)).slice(0, 10).map((s) => s.domaine);

function ouvrirSite(site) {
  radState.site = site; dessinerRadar();
  $("rad-site").scrollIntoView({ block: "start" }); $("rad-site").focus({ preventScroll: true });
}

function panneauVentes(m) {
  const etudies = (sitesDe(m)?.liste || []).map((s) => etudeDe(m, s)).filter(Boolean).sort((a, b) => b.trafic.achat - a.trafic.achat);
  if (!etudies.length) return "";
  return panel("Ventes estimées des sites étudiés", el("div", {},
    el("p", { class: "section-note", text: `Hypothèse, pas une mesure : ${nb1(radState.conversion)} clics sur 100 achètent, réglable plus bas. Seules comptent les visites venues de Google, sur des recherches proches d'un achat, sans celles qui citent le nom du site.` }),
    hbars(etudies, {
      label: (o) => o.site, value: (o) => ventesDe(o).milieu, fmt: (v) => `${num(v)} ventes`,
      sub: (o) => `${fourchette(ventesDe(o))} par mois · prix d'entrée : ${prixTexte(o.repere)}`,
      tipLines: (o) => [o.site, `${num(Math.round(o.trafic.total))} visites Google par mois`, `${num(Math.round(o.trafic.achat))} proches d'un achat`, `Montant : ${caTexte(ventesDe(o))}`],
      onPick: (o) => ouvrirSite(o.site), picked: (o) => o.site === radState.site,
    })), true);
}

function ficheSite(m) {
  const s = (sitesDe(m)?.liste || []).find((x) => x.domaine && x.domaine === radState.site);
  if (!s) return "";
  const o = etudeDe(m, s), recherches = s.exemples ? s.exemples.split(", ") : [];
  const surMarche = el("div", {}, el("h4", { text: `Recherches de ce marché où il apparaît (${num(recherches.length)})` }), el("p", { text: recherches.join(", ") }));
  const cadre = (...contenu) => el("section", { class: "panel wide", id: "rad-site", tabindex: "-1", "aria-labelledby": "rad-site-titre" },
    el("h3", { id: "rad-site-titre" }, lienSite(s), el("small", { class: "muted", text: ` ${TYPES_SITE[s.type]}` })), ...contenu.filter(Boolean));
  const etudier = (texte) => el("button", { type: "button", class: "secondary more", text: texte, onclick: () => preparer("radar_offres", { sites: s.domaine, location: m.location_code }) });
  if (!o) return cadre(surMarche, el("p", { text: `L'offre, les prix et tous les mots-clés de ce site n'ont pas encore été relevés. Comptez environ ${usd(COUT_ETUDE)}.` }), etudier("Préparer l'étude de ce site"));
  const v = ventesDe(o), panier = el("input", { id: "rad-panier", type: "number", min: 0.01, max: 1000000, step: "any", value: v.montant ?? "", inputmode: "decimal", placeholder: "Prix inconnu" });
  panier.addEventListener("change", () => {
    if (!panier.reportValidity()) return;
    if (panier.value) radState.panier[o.site] = Number(panier.value); else delete radState.panier[o.site];
    dessinerRadar(); $("rad-panier").focus({ preventScroll: true });
  });
  const lienPage = (u) => { let c = u, nom; try { c = new URL(u); nom = decodeURI(c.pathname); } catch { return u; } return ["http:", "https:"].includes(c.protocol) ? el("a", { href: c.href, target: "_blank", rel: "noopener noreferrer", text: c.pathname === "/" ? "Accueil" : nom.slice(0, 60) }) : u; };
  return cadre(
    el("p", { class: "section-note", text: `Étudié le ${day(o.collected_at)}, pays : ${paysDe(m.location_code)}.` }),
    kpiList([
      ["Visites Google par mois", num(Math.round(o.trafic.total)), o.visites_pub ? `estimées, dont ${num(Math.round(o.visites_pub))} par des annonces` : "estimées, sans annonce repérée"],
      ["Proches d'un achat", num(Math.round(o.trafic.achat)), `sans ${num(Math.round(o.trafic.marque))} visites qui citent son nom`],
      ["Prix d'entrée", prixTexte(o.repere), o.repere ? (o.repere.periode ? "première formule affichée" : `prix du milieu, sur ${num(o.repere.nb)}`) : "aucun prix écrit sur les pages lues"],
      ["Ventes par mois, hypothèse", fourchette(v), `de ${nb1(radState.conversion / 2)} à ${nb1(radState.conversion * 2)} clics sur 100`],
      ["Montant par mois, hypothèse", caTexte(v), o.repere?.periode === "mois" && !v.saisi ? "premier mois de ces nouvelles ventes" : "ventes × prix"],
    ]),
    el("div", { class: "opp-hyp" }, el("div", {}, el("label", { for: "rad-panier", text: `Prix moyen d'une vente (${SYMBOLES[v.devise] || v.devise})` }), panier)),
    el("h4", { text: "Ce qu'il vend" }),
    o.pages.length ? el("dl", { class: "opp-qualite" }, [
      ["Promesse", o.titre || "Pas de titre principal sur l'accueil."], o.presentation ? ["Présentation", o.presentation] : null,
      o.parties.length ? ["Thèmes de l'accueil", o.parties.join(" · ")] : null, ["Conditions affichées", o.signes.length ? o.signes.join(", ") : "Aucune repérée"],
      ["Pages lues", el("span", {}, o.pages.flatMap((u, i) => [i ? ", " : "", lienPage(u)]))],
    ].filter(Boolean).map(([t, x]) => el("div", {}, el("dt", { text: t }), el("dd", {}, x)))) : el("p", { text: "Ses pages n'ont pas pu être lues : le site refuse sans doute les robots. Ouvrez-le pour voir son offre." }),
    el("h4", { text: `Prix affichés (${num(o.prix.length)})` }),
    o.prix.length ? texteTableau([["Offre"], ["Prix", true], ["Texte d'origine"], ["Page"]], o.prix.map((p) => [p.option ? el("span", {}, p.offre || "–", el("small", { class: "muted", text: " (option)" })) : p.offre || "–", `${p.a_partir ? "dès " : ""}${prixTexte({ ...p, montant: p.prix })}`, p.phrase, lienPage(p.page)]))
      : el("p", { text: o.signes.includes("sur devis") || o.signes.includes("démonstration") ? "Aucun prix écrit : il faut demander un devis ou une démonstration. Afficher un prix clair peut vous distinguer." : "Aucun prix trouvé sur les pages lues. Il peut se trouver sur une autre page." }),
    el("h4", { text: `Mots-clés sur lesquels il se positionne (${o.mots_total === null ? num(o.mots.length) : num(o.mots_total)})` }),
    o.mots.length ? el("div", {}, el("p", { class: "section-note", text: `Les ${num(o.mots.length)} qui lui apportent le plus de visites.` }),
      el("div", { class: "lieux-scroll" }, texteTableau([["Mot-clé"], ["Position", true], ["Recherches/mois", true], ["Visites/mois", true], ["Prix du clic", true], ["Nature"]], o.mots.map((x) => [
        x.mot, x.rang === null ? "–" : num(x.rang), x.volume === null ? "–" : num(x.volume), x.visites === null ? "–" : num(Math.round(x.visites)), x.cpc === null ? "–" : usd(x.cpc),
        [x.publicite ? "Annonce" : null, x.marque ? "Cite son nom" : ["commercial", "transactional"].includes(x.intention) ? "Proche d'un achat" : "S'informer"].filter(Boolean).join(" · ")])))) : el("p", { text: "Aucun mot-clé connu pour ce site dans ce pays." }),
    surMarche,
    el("p", { class: "result-note", text: "Ces ventes sont un ordre de grandeur pour comparer les sites entre eux. Elles ignorent les ventes venues des réseaux sociaux, des e-mails ou des habitués, et ne disent rien du bénéfice. Les prix sont relevés automatiquement : vérifiez-les sur la page." }),
    etudier("Refaire l'étude"));
}

function etapesAvant(m, test, clic) {
  const mot = m.mots[0]?.keyword;
  return el("ol", { class: "g-etapes" }, [
    `Cherchez « ${mot} » dans Google${m.location_code === 2250 ? "" : `, réglé sur le pays ${paysDe(m.location_code)}`}. S'il y a au moins trois annonces, des entreprises vendent déjà ici.`,
    sitesDe(m) ? "Ouvrez les sites « À lire en premier » ci-dessus. Notez ce qu'ils vendent, leur prix et ce qui manque." : "Ouvrez les trois premières annonces. Notez ce qu'elles vendent, leur prix et ce qui manque.",
    m.condition || m.acces === "inconnu" ? "Vérifiez que vous avez le droit de vendre cette offre." : null,
    "Choisissez une offre simple, avec un prix clair, livrable en quelques jours.",
    `Faites une page de vente et achetez ${num(test)} clics, environ ${EUR(test * clic, 0)}. Sans aucune vente, changez d'offre ou de marché.`,
  ].filter(Boolean).map((t) => el("li", { text: t })));
}

function ficheMarche(m) {
  const [classe, mention] = ACCES[m.acces], clic = m.cpc * HYP_COMMUNES.change, test = clicsDeTest({ contact: radState.conversion });
  const conv = el("input", { id: "rad-conv", type: "number", min: 0.1, max: 50, step: "any", value: radState.conversion, required: true, inputmode: "decimal" });
  conv.addEventListener("change", () => { if (!conv.reportValidity()) return; radState.conversion = Number(conv.value); dessinerRadar(); $("rad-conv").focus({ preventScroll: true }); });
  return el("section", { class: "opp-fiche", id: "rad-fiche", tabindex: "-1", "aria-labelledby": "rad-fiche-titre" },
    el("h3", { id: "rad-fiche-titre" }, m.nom, el("span", { class: `stamp ${classe}`, text: mention })),
    el("p", { class: "opp-sous", text: `Internautes, pays : ${paysDe(m.location_code)} · ${num(m.nb)} recherches différentes${m.nouveaux ? ` · ${num(m.nouveaux)} trouvées sans mot de départ` : ""}` }),
    kpiList([
      ["Note", `${m.note} / 100`, "cinq signes sur 20"],
      ["Recherches par mois", num(m.volume), "sans les variantes"],
      ["Prix du clic", EUR(clic), "ce que paient les annonceurs, en moyenne"],
      ["Marge minimale par vente", EUR(clic / (radState.conversion / 100), 0), `si ${nb1(radState.conversion)} clics sur 100 achètent`],
      ["Budget d'un test", EUR(test * clic, 0), `${num(test)} clics`],
    ]),
    el("div", { class: "panels" },
      panel("D'où vient la note", el("div", {}, texteTableau([["Signe"], ["Points sur 20", true], ["Ce qu'il mesure"]], SIGNES.map(([k, nom, sens]) => [nom, num(m.points[k]), sens])),
        m.mois.length < 12 ? el("p", { class: "result-note", text: "Pas assez d'historique : la régularité vaut 10 par défaut." }) : null)),
      panel("Ce qu'on peut y vendre", m.vendre ? el("dl", { class: "opp-qualite" }, [["Qui achète", m.acheteur], ["Offre rapide à lancer", m.vendre], ["Conditions", m.condition || "Aucune autorisation particulière pour ces offres, à notre connaissance."]].map(([t, x]) => el("div", {}, el("dt", { text: t }), el("dd", { text: x }))))
        : el("p", { text: "Ce groupe a été formé automatiquement, par un mot commun. Lisez les recherches ci-dessous pour juger s'il s'agit d'un vrai marché, et vérifiez les conditions pour y vendre." })),
      panneauSites(m),
      panneauVentes(m),
      ficheSite(m),
      panel("Avant d'investir", el("div", {}, etapesAvant(m, test, clic),
        el("div", { class: "opp-hyp" }, el("div", {}, el("label", { for: "rad-conv", text: "Hypothèse : clics sur 100 qui achètent" }), conv)),
        el("p", { class: "result-note", text: "2 sur 100 est une hypothèse de départ, pas une mesure. Seul votre test donnera le vrai chiffre." })), true),
      m.mois.length ? panel("Demande des derniers mois", lineChart(m.mois, { value: (x) => x.volume, label: (x) => x.ym, tipLines: (x) => [monthLabel(x.ym, true), `${num(x.volume)} recherches`] }), true) : "",
      panel("Recherches de ce marché", el("div", {}, el("p", { class: "section-note", text: "« Étudier » prépare une analyse Mot-clé 360° de cette recherche. Rien n'est lancé ni payé sans votre confirmation." }),
        el("div", { class: "lieux-scroll" }, texteTableau([["Recherche"], ["Recherches/mois", true], ["Prix du clic", true], ["Concurrence /100", true], [""]], m.mots.map((x) => [
          x.variantes > 1 ? el("span", {}, x.keyword, el("small", { class: "muted", text: ` et ${x.variantes - 1} variante${x.variantes > 2 ? "s" : ""}` })) : x.keyword,
          num(x.volume), usd(x.cpc), num(x.concurrence), el("button", { type: "button", class: "row-button", "aria-label": `Étudier « ${x.keyword} »`, text: "Étudier", onclick: () => preparer("keyword_360", { keyword: x.keyword, location: m.location_code }) })])))), true)));
}

function dessinerRadar() {
  const d = paysChoisi(), box = $("rad-content"), s = radState.d.seuils, derniere = derniereDe(d.location_code), nomPays = paysDe(d.location_code);
  const chercher = panel(d.marches.length ? "Chercher d'autres marchés" : `Chercher les marchés : ${nomPays}`, el("div", {},
    el("p", { text: "La console demande la liste des recherches les plus demandées du pays, sans mot de départ, et garde celles où le clic est cher et la concurrence forte. Comptez environ 0,13 $ pour 1 000 recherches." }),
    el("p", { class: "result-note", text: derniere ? `Dernière recherche pour ce pays : ${day(derniere.collected_at)}, ${num(derniere.gardees)} recherches gardées sur ${num(derniere.disponibles)} disponibles, ${usd(derniere.cout)}. La relancer avec les mêmes réglages redonnerait presque la même liste.` : "Aucune recherche sans mot de départ n'a encore été lancée pour ce pays." }),
    el("button", { type: "button", class: "secondary more", text: "Préparer la recherche", onclick: () => preparer("radar", { location: d.location_code }) })), true);
  if (!d.marches.length) return box.replaceChildren(el("div", { class: "opp-filtres" }, choixPays()), el("p", { class: "empty", text: `Pas encore de données pour ce pays : ${nomPays}.` }), el("div", { class: "panels" }, chercher));
  const liste = marchesVisibles();
  if (!liste.some((m) => m.id === radState.id)) radState.id = liste[0]?.id || null;
  const choisi = liste.find((m) => m.id === radState.id), [titre, valeur, fmt] = TRIS_RADAR[radState.tri];
  const change = (cle) => (v) => { radState[cle] = v; if (cle !== "tri") radState.id = null; dessinerRadar(); };
  box.replaceChildren(
    radState.d.tronque ? el("p", { class: "banner", role: "alert", text: "Trop de recherches pour être toutes lues : les moins demandées manquent." }) : "",
    kpiList([
      ["Recherches différentes", num(d.distinctes), `clic ≥ ${s.cpc} $, concurrence ≥ ${s.concurrence}, ${s.volume} recherches ou plus`],
      ["Marchés", num(liste.length), "avec ce filtre"],
      ["À étudier en premier", num(liste.filter(aEtudier).length), "ouverts, 60 sur 100 ou plus"],
      ["Demande", num(liste.reduce((a, m) => a + m.volume, 0)), "recherches par mois"],
    ]),
    el("div", { class: "opp-filtres" }, choixPays(), choixListe("Afficher", radState.acces, FILTRES_ACCES, change("acces")),
      choixListe("Classer par", radState.tri, Object.entries(TRIS_RADAR).map(([k, [t]]) => [k, t]), change("tri"))),
    el("div", { class: "panels" },
      panel(`${titre} : ${nomPays}`, hbars(liste, {
        label: (m) => m.nom, value: valeur, fmt,
        sub: (m) => `${num(m.volume)} recherches/mois · clic à ${EUR(m.cpc * HYP_COMMUNES.change)} · ${ACCES[m.acces][1].toLowerCase()}${m.nb < 3 ? " · peu de données" : ""}`,
        tipLines: (m) => [m.nom, ...SIGNES.map(([k, nom]) => `${nom} : ${m.points[k]} sur 20`)],
        onPick: (m) => { radState.id = m.id; radState.site = null; radState.typeSite = ""; radState.tousSites = false; dessinerRadar(); $("rad-fiche").scrollIntoView({ block: "start" }); $("rad-fiche").focus({ preventScroll: true }); }, picked: (m) => m.id === radState.id,
        empty: "Aucun marché avec ce filtre.",
      }), true),
      panel("Ce que dit le radar", constatsRadar(d, liste), true)),
    choisi ? ficheMarche(choisi) : "",
    el("div", { class: "panels opp-fiche" }, chercher,
      d.isolees.nb ? panel("Recherches non classées", el("div", {}, el("p", { class: "section-note", text: "Elles passent les seuils mais ne ressemblent à aucune autre. Parcourez-les : une idée peut s'y cacher." }),
        el("p", { text: d.isolees.mots.map((x) => `${x.keyword} (${num(x.volume)})`).join(", ") })), true) : "",
      panel("Recherches écartées", texteTableau([["Raison"], ["Nombre", true], ["Exemples"]], d.ecartes.filter((e) => e.nb).map((e) => [e.nom, num(e.nb), e.exemples.join(", ")])), true),
      panel("Limites", el("ul", {}, [
        "Un clic cher prouve que des entreprises paient, pas que vous gagnerez de l'argent. Elles sont aussi vos concurrentes.",
        "Le tri par marché et la note sont automatiques. Ils servent à choisir quoi étudier, pas à décider seuls.",
        "Les offres et les conditions indiquées sont des repères pour la France. Pour un autre pays, seul le risque d'activité réglementée est signalé. Faites vérifier vos obligations avant de vendre.",
        "Le prix du clic est une moyenne en dollars, convertie à 0,90 € pour 1 $.",
      ].map((t) => el("li", { text: t }))), true)));
}

async function loadRadar(force = false) {
  if (!force && radState.d && Date.now() - radState.loadedAt < 600000) return;
  if (radState.loading) return radState.loading;
  $("rad-status").textContent = "Lecture des marchés…";
  radState.loading = (async () => {
    try {
      radState.d = await api(`/api/data?view=radar${force ? "&refresh=1" : ""}`);
      radState.loadedAt = Date.now();
      if (!radState.d.pays.some((p) => p.location_code === radState.pays) && radState.d.pays[0] && !force) radState.pays = radState.d.pays[0].location_code;
      // Les noms de pays arrivent à part : sans eux, l'onglet reste utilisable.
      if (!radState.liste) lirePays().then((x) => { radState.liste = x.pays.filter((p) => p.code && p.langues_labs.length); if (!$("rad-content").contains(document.activeElement)) dessinerRadar(); }).catch(() => {});
      dessinerRadar();
      $("rad-status").textContent = `Lu à ${new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })} ·`;
    } catch (err) {
      $("rad-status").textContent = "";
      $("rad-content").replaceChildren(el("p", { class: "banner", role: "alert", text: err.message }));
    } finally {
      radState.loading = null;
    }
  })();
  return radState.loading;
}
window.loadRadarView = () => loadRadar();
$("rad-refresh").addEventListener("click", () => loadRadar(true));
