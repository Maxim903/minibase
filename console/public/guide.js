// Onglet « Guide » : mode d'emploi de la console. Le texte est dans guide.html.
// La partie « champ par champ » vient de actions.json : elle suit toute seule les formulaires (vérifié par les tests).
// Utilise les fonctions de app.js (el, $, state, showView).
"use strict";

/* Que mettre dans chaque champ : « action.champ » l'emporte sur « champ ». */
const AIDE_CHAMPS = {
  "keyword": "Le mot-clé à analyser, comme les internautes le tapent.",
  "secteur": "Le secteur de vos notions. Choisissez une proposition ou tapez un autre nom.",
  "releves_estimation.secteur": "Le secteur de l'étude. Il doit être le même que celui du futur rapport.",
  "releves_collecte.secteur": "Le secteur de l'étude. Il doit être le même que celui du futur rapport.",
  "rapport.secteur": "Le secteur des collectes à lire.",
  "rapport_modele.secteur": "Le secteur dont le modèle doit prendre le vocabulaire.",
  "location": "Choisissez le pays dans la liste : son code se remplit seul.",
  "releves_estimation.location": "Choisissez le pays, puis la ville. Les résultats seront ceux qu'une personne voit à cet endroit.",
  "releves_collecte.location": "Choisissez le pays, puis la ville. Les résultats seront ceux qu'une personne voit à cet endroit.",
  "rapport.location": "Le pays des collectes à lire.",
  "ville": "Laissez vide pour tout le pays.",
  "langue": "Elle est proposée d'après le pays. Changez-la si vos recherches sont dans une autre langue.",
  "ads_locations": "Cherchez une ville puis cliquez sur « Ajouter cette ville ». Laissez vide pour ne mesurer que le pays.",
  "depth": "De 0 à 4. Plus le chiffre est haut, plus la recherche va loin et coûte cher. 1 suffit pour commencer.",
  "limit": "Nombre maximal de mots-clés demandés à chaque source. 100 convient à la plupart des cas.",
  "expand": "Relance la recherche sur les meilleurs mots-clés trouvés. 0 = non.",
  "load_bq": "Laissez coché, sinon les résultats n'apparaîtront pas dans la console.",
  "keyword_360_bq.target": "« all » recharge tout. Sinon, collez l'adresse d'une analyse.",
  "famille_a_bq.target": "« all » recharge tout. Sinon, collez l'identifiant d'une collecte.",
  "releves_bq.target": "« all » recharge tout. Sinon, une étude, ou une étude et son passage.",
  "max_notions": "Limite le nombre de notions, utile pour un essai. Vide = toutes les notions actives.",
  "match": "Tapez les premières lettres d'une notion, puis choisissez-la dans la liste. Le signe | en ajoute une autre. Une notion prend aussi celles dont le libellé la contient.",
  "radar.run_id": "Vide pour une nouvelle recherche. Sinon, l'identifiant de celle à terminer, avec les mêmes réglages.",
  "radar.max_cost": "Si l'estimation dépasse ce montant, la recherche ne démarre pas et rien n'est dépensé.",
  "nombre": "1 000 suffit pour commencer. Chaque tranche de 1 000 coûte environ 0,13 $.",
  "clic_min": "Plus il est haut, plus les annonceurs de ce marché dépensent. 3 $ est un bon départ.",
  "concurrence_min": "0 = aucun annonceur, 100 = beaucoup. À partir de 40, des entreprises se disputent déjà la recherche.",
  "volume_min": "Écarte les recherches trop rares pour vendre régulièrement.",
  "volume_max": "Au-delà de 10 000, on trouve surtout des marques et des mots trop larges. 0 = sans limite.",
  "contient": "Laissez vide pour découvrir tous les marchés. Un mot comme « entreprise » limite la recherche.",
  "radar_offres.run_id": "Vide pour une nouvelle étude. Sinon, l'identifiant de celle à terminer.",
  "radar_offres.sites": "Une adresse par site, sans « https:// ». Rempli automatiquement depuis la liste des sites d'un marché.",
  "radar_offres.max_cost": "L'estimation compte le cas le plus cher, environ 0,033 $ par site. Si elle dépasse ce montant, rien n'est lancé ni dépensé.",
  "radar_sites.run_id": "Vide pour une nouvelle liste. Sinon, l'identifiant de celle à terminer, avec les mêmes réglages.",
  "radar_sites.pages": "La console lit la première page de Google pour les premières recherches de la liste. C'est là qu'elle voit les annonces.",
  "radar_sites.max_cost": "Si l'estimation dépasse ce montant, rien n'est lancé ni dépensé.",
  "marche": "Le même nom que dans le Radar, sinon la liste ne sera pas reliée au marché.",
  "recherches": "Les plus importantes d'abord. Rempli automatiquement depuis la fiche du marché.",
  "min_volume": "Sous ce nombre de recherches par mois, le mot-clé n'a ni intention ni historique.",
  "run_id": "Vide pour une nouvelle collecte. Sinon, l'identifiant de la collecte à poursuivre.",
  "steps": "a1 formulations, a2 suggestions de Google, a3 intention, a4 volumes officiels, a5 historique, a6 territoires. Retirez a6 pour un petit essai : elle coûte environ 8 $.",
  "geo": "departements_villes, departements, ou aucune. Ne sert que pour la France, avec l'étape a6.",
  "geo_top": "Nombre de mots-clés mesurés dans chaque territoire, les plus recherchés d'abord. Au-delà de 1 000, le prix de a6 augmente.",
  "keep_collected": "À cocher seulement pour terminer une collecte interrompue sans collecter les notions restantes.",
  "max_cost": "La collecte s'arrête avant de dépasser ce montant. Mettez-le juste au-dessus de l'estimation.",
  "releves_collecte.max_cost": "Si l'estimation dépasse ce montant, le passage ne démarre pas et rien n'est dépensé.",
  "mode": "verifier contrôle sans rien écrire, charger enregistre les tables, inspecter montre les sources brutes.",
  "etude": "Minuscules, chiffres et tirets, comme licenciement-lyon. Pour un nouveau passage, remettez le même identifiant.",
  "rapport.etude": "Laissez vide : la console prend l'étude la plus récente sur ce thème.",
  "requetes": "Vos recherches, séparées par des points-virgules. Pour ranger une recherche dans un thème : avocat licenciement | licenciement.",
  "collecte": "À la place d'une liste : l'identifiant d'une collecte famille A, dont les recherches les plus demandées seront reprises.",
  "releves_estimation.match": "Avec une collecte : un mot contenu dans le libellé des notions à prendre.",
  "releves_collecte.match": "Avec une collecte : un mot contenu dans le libellé des notions à prendre.",
  "top": "Avec une collecte : combien de recherches reprendre.",
  "domaine": "Une précision libre, comme droit du travail.",
  "appareils": "ordinateur,mobile pour les deux, ou un seul des deux.",
  "mode_ia_max": "Combien de recherches interroger aussi dans le Mode IA. 0 = aucune.",
  "offre": "Une étiquette pour vous repérer : synthese, etude, diagnostic ou suivi.",
  "client_no": "Un numéro, jamais un nom.",
  "passage": "Vide pour un nouveau passage. Sinon, l'identifiant du passage interrompu.",
  "phase": "Pour un diagnostic : avant ou apres une modification du site. Sinon, aucune.",
  "termes": "Les mots que vous employez entre professionnels. Vide : ils sont déjà réglés pour le licenciement ; ailleurs, l'IA en propose.",
  "phrases": "Ce que les gens vous disent vraiment, avec leurs mots. Jamais de nom ni de détail permettant de reconnaître quelqu'un.",
  "ia": "L'IA ne donne que des idées à tester. Sans recherche réelle constatée, elles sont abandonnées.",
  "pages": "Pages bien placées sur les termes professionnels. La console lit toutes les recherches qui y mènent.",
  "verifications": "Pour les idées de l'IA, vos phrases et les suggestions : combien en chercher une à une dans Google. Celles qui mènent à une page étudiée n'en ont pas besoin.",
  "theme": "Un sujet précis, comme licenciement ou accident du travail.",
  "mots": "D'autres mots du même thème, séparés par des points-virgules. Vide = le thème lui-même.",
};
const VALEURS = { "location 2250": "France (2250)", "location 1006410": "Lyon (1006410)" };

function valeurDeDepart(p) {
  if (p.type === "bool") return p.default ? "coché" : "non coché";
  if (p.default === undefined || p.default === null) return p.required ? "à remplir" : "vide";
  return VALEURS[`${p.name} ${p.default}`] || String(p.default);
}

function aideActions() {
  return Object.entries(state.actions).map(([cle, a]) => el("details", { class: "g-action" },
    el("summary", {}, el("strong", { text: a.label }), el("span", { class: "g-groupe", text: `${a.group} · ${a.cost}` })),
    el("p", { text: a.description }),
    a.params.length ? el("div", { class: "table-wrap" }, el("table", { class: "result-table g-table" },
      el("thead", {}, el("tr", {}, ["Champ", "Que mettre", "Au départ"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, a.params.map((p) => el("tr", {}, el("td", { text: p.label }),
        el("td", { text: AIDE_CHAMPS[`${cle}.${p.name}`] || AIDE_CHAMPS[p.name] || "" }), el("td", { text: valeurDeDepart(p) }))))))
      : el("p", { text: "Aucun champ à remplir : cliquez sur « Lancer »." }),
    el("button", { type: "button", "data-lancer": cle, text: "Ouvrir ce formulaire" })));
}

/** Ouvre le formulaire d'une action, dans l'onglet où il se trouve. */
function ouvrirAction(cle) {
  showView(state.actions[cle]?.group === "Rapports" ? "rapports" : "workspace");
  const bloc = document.querySelector(`form[data-action="${cle}"]`)?.closest("details");
  if (!bloc) return;
  bloc.open = true;
  bloc.scrollIntoView({ block: "start" });
  bloc.querySelector("summary").focus({ preventScroll: true });
}

const sansAccent = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/’/g, "'").toLowerCase();

function chercherDansLeGuide() {
  const mots = sansAccent($("guide-q").value).split(/\s+/).filter(Boolean);
  const contient = (n) => { const t = sansAccent(n.textContent); return mots.every((m) => t.includes(m)); };
  let n = 0;
  for (const partie of document.querySelectorAll(".g-partie")) {
    partie.hidden = !contient(partie);
    n += !partie.hidden;
    document.querySelector(`#guide-sommaire a[href="#${partie.id}"]`).parentNode.hidden = partie.hidden;
  }
  // Dans la liste des actions, n'ouvrir que celles qui contiennent les mots cherchés.
  for (const d of document.querySelectorAll(".g-action")) d.open = mots.length > 0 && contient(d);
  $("guide-compte").textContent = !mots.length ? "" : n ? `${n} partie${n > 1 ? "s" : ""} sur ce sujet` : "Rien sur ce sujet. Essayez un autre mot.";
}

let guideCharge = null;
window.loadGuideView = () => {
  guideCharge ??= fetch("/guide.html").then((r) => {
    if (!r.ok) throw new Error(`Erreur ${r.status}`);
    return r.text();
  }).then((html) => {
    const doc = new DOMParser().parseFromString(html, "text/html");
    $("guide-texte").replaceChildren(...doc.body.children);
    $("g-actions").replaceChildren(...aideActions());
    $("guide-sommaire").replaceChildren(...[...document.querySelectorAll(".g-partie")].map((p) =>
      el("li", {}, el("a", { href: `#${p.id}`, text: p.querySelector("h3").textContent }))));
    for (const b of $("guide-texte").querySelectorAll("[data-vue], [data-lancer]")) b.classList.add("row-button");
  }).catch((err) => {
    guideCharge = null; // un nouvel essai se fera à la prochaine ouverture
    $("guide-texte").replaceChildren(el("p", { class: "banner", role: "alert", text: `Guide indisponible : ${err.message}` }));
  });
};

$("guide").addEventListener("click", (e) => {
  const b = e.target.closest("[data-vue], [data-lancer]");
  if (b) return b.dataset.vue ? (showView(b.dataset.vue), window.scrollTo(0, 0)) : ouvrirAction(b.dataset.lancer);
  const lien = e.target.closest('a[href^="#g-"]');
  if (!lien) return;
  e.preventDefault();
  const cible = document.querySelector(lien.getAttribute("href"));
  if (cible.hidden) { $("guide-q").value = ""; chercherDansLeGuide(); }
  cible.setAttribute("tabindex", "-1");
  cible.focus({ preventScroll: true });
  cible.scrollIntoView({ block: "start" });
});
$("guide-q").addEventListener("input", chercherDansLeGuide);
$("guide-imprimer").addEventListener("click", () => window.print());
// À l'impression, tout le guide est déplié.
let replier = [];
window.addEventListener("beforeprint", () => { replier = [...document.querySelectorAll(".g-action:not([open])")]; for (const d of replier) d.open = true; });
window.addEventListener("afterprint", () => { for (const d of replier) d.open = false; });
