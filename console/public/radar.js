// Onglet « Radar » : partir des marchés où des annonceurs paient déjà, au lieu d'un mot choisi au hasard.
// Tri et note : console/lib/radar.js. Données : /api/data?view=radar. Lire l'onglet ne coûte rien.
"use strict";

const radState = { d: null, loadedAt: 0, loading: null, acces: "ouvert", tri: "note", id: null, conversion: 2 };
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

const marchesVisibles = () => radState.d.marches.filter((m) => !radState.acces || (radState.acces === "libre" ? m.acces === "libre" : m.acces !== "reglemente"))
  .sort((a, b) => TRIS_RADAR[radState.tri][1](b) - TRIS_RADAR[radState.tri][1](a) || b.volume - a.volume);
/** Un marché reconnu, ouvert, bien noté et vu à travers au moins trois recherches : pas une exception. */
const aEtudier = (m) => ["libre", "verifier"].includes(m.acces) && m.note >= PREMIERS && m.nb >= 3;

/** Ouvre un formulaire de l'onglet « Lancer et suivre », prérempli. Rien ne part sans confirmation. */
function preparer(action, valeurs = {}) {
  ouvrirAction(action);
  const form = document.querySelector(`form[data-action="${action}"]`);
  for (const [k, v] of Object.entries(valeurs)) if (form?.elements[k]) form.elements[k].value = v;
  // Formulaire déjà ouvert : la liste des pays doit suivre le code.
  const pays = valeurs.location && form?.querySelector(`option[data-code="${Number(valeurs.location)}"]`);
  if (pays && !pays.selected) { pays.selected = true; pays.closest("select").dispatchEvent(new Event("change")); }
}

function constatsRadar(d, liste) {
  const premiers = liste.filter(aEtudier).sort((a, b) => b.note - a.note).slice(0, 3), regl = d.marches.filter((m) => m.acces === "reglemente");
  const total = d.marches.reduce((a, m) => a + m.volume, 0), fragiles = liste.filter((m) => m.nb < 3).length;
  return el("ul", {}, [
    premiers.length ? `À étudier en premier : ${premiers.map((m) => `« ${m.nom} »`).join(", ")}.` : "Aucun marché ouvert ne dépasse 60 sur 100 avec ces filtres.",
    regl.length ? `${pc(regl.reduce((a, m) => a + m.volume, 0) / total)} de la demande trouvée concerne des activités réglementées (${regl.map((m) => m.nom.toLowerCase()).join(", ")}). Elles paraissent attirantes, mais on ne peut pas y vendre sans autorisation.` : null,
    fragiles ? `${num(fragiles)} marché${fragiles > 1 ? "s reposent" : " repose"} sur une ou deux recherches seulement : à confirmer avant d'y croire.` : null,
    d.derniere ? null : "Ces marchés viennent seulement de vos anciennes collectes, donc surtout du droit et du travail. Une recherche sans mot de départ montrera les autres secteurs.",
  ].filter(Boolean).map((t) => el("li", { text: t })));
}

function etapesAvant(m, test, clic) {
  const mot = m.mots[0]?.keyword;
  return el("ol", { class: "g-etapes" }, [
    `Tapez « ${mot} » dans Google. S'il y a au moins trois annonces, des entreprises vendent déjà ici.`,
    "Ouvrez les trois premières annonces. Notez ce qu'elles vendent, leur prix et ce qui manque.",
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
    el("p", { class: "opp-sous", text: `Internautes en ${paysDe(m.location_code)} · ${num(m.nb)} recherches différentes${m.nouveaux ? ` · ${num(m.nouveaux)} trouvées sans mot de départ` : ""}` }),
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
  const d = radState.d, box = $("rad-content"), s = d.seuils;
  const chercher = panel("Chercher d'autres marchés", el("div", {},
    el("p", { text: "La console demande la liste des recherches les plus demandées du pays, sans mot de départ, et garde celles où le clic est cher et la concurrence forte. Comptez environ 0,13 $ pour 1 000 recherches." }),
    el("p", { class: "result-note", text: d.derniere ? `Dernière recherche : ${day(d.derniere.collected_at)}, ${num(d.derniere.gardees)} recherches gardées sur ${num(d.derniere.disponibles)} disponibles, ${usd(d.derniere.cout)}.` : "Aucune recherche de ce type n'a encore été lancée." }),
    el("button", { type: "button", class: "secondary more", text: "Préparer la recherche", onclick: () => preparer("radar") })), true);
  if (!d.marches.length) return box.replaceChildren(el("p", { class: "empty", text: "Aucun marché ne passe les seuils pour l'instant." }), el("div", { class: "panels" }, chercher));
  const liste = marchesVisibles();
  if (!liste.some((m) => m.id === radState.id)) radState.id = liste[0]?.id || null;
  const choisi = liste.find((m) => m.id === radState.id), [titre, valeur, fmt] = TRIS_RADAR[radState.tri];
  const change = (cle) => (v) => { radState[cle] = v; if (cle !== "tri") radState.id = null; dessinerRadar(); };
  const plusieursPays = new Set(d.marches.map((m) => m.location_code)).size > 1;
  box.replaceChildren(
    d.tronque ? el("p", { class: "banner", role: "alert", text: "Trop de recherches pour être toutes lues : les moins demandées manquent." }) : "",
    kpiList([
      ["Recherches retenues", num(d.lues), `clic ≥ ${s.cpc} $, concurrence ≥ ${s.concurrence}, ${s.volume} recherches ou plus`],
      ["Marchés", num(liste.length), "avec ce filtre"],
      ["À étudier en premier", num(liste.filter(aEtudier).length), "ouverts, 60 sur 100 ou plus"],
      ["Demande", num(liste.reduce((a, m) => a + m.volume, 0)), "recherches par mois"],
    ]),
    el("div", { class: "opp-filtres" }, choixListe("Afficher", radState.acces, FILTRES_ACCES, change("acces")),
      choixListe("Classer par", radState.tri, Object.entries(TRIS_RADAR).map(([k, [t]]) => [k, t]), change("tri"))),
    el("div", { class: "panels" },
      panel(titre, hbars(liste, {
        label: (m) => m.nom + (plusieursPays ? ` (${paysDe(m.location_code)})` : ""), value: valeur, fmt,
        sub: (m) => `${num(m.volume)} recherches/mois · clic à ${EUR(m.cpc * HYP_COMMUNES.change)} · ${ACCES[m.acces][1].toLowerCase()}${m.nb < 3 ? " · peu de données" : ""}`,
        tipLines: (m) => [m.nom, ...SIGNES.map(([k, nom]) => `${nom} : ${m.points[k]} sur 20`)],
        onPick: (m) => { radState.id = m.id; dessinerRadar(); $("rad-fiche").scrollIntoView({ block: "start" }); $("rad-fiche").focus({ preventScroll: true }); }, picked: (m) => m.id === radState.id,
        empty: "Aucun marché avec ce filtre.",
      }), true),
      panel("Ce que dit le radar", constatsRadar(d, liste), true)),
    choisi ? ficheMarche(choisi) : "",
    el("div", { class: "panels opp-fiche" }, chercher,
      panel("Recherches écartées", texteTableau([["Raison"], ["Nombre", true], ["Exemples"]], d.ecartes.filter((e) => e.nb).map((e) => [e.nom, num(e.nb), e.exemples.join(", ")])), true),
      panel("Limites", el("ul", {}, [
        "Un clic cher prouve que des entreprises paient, pas que vous gagnerez de l'argent. Elles sont aussi vos concurrentes.",
        "Le tri par marché et la note sont automatiques. Ils servent à choisir quoi étudier, pas à décider seuls.",
        "Les offres et les conditions indiquées sont des repères pour la France. Faites vérifier vos obligations avant de vendre.",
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
