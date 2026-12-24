// Du calcul au rapport : place les données d'un thème dans la structure commune à tous les rapports.
// droit = contenus/<theme>.js (rédigé, sourcé) ou null : les champs juridiques restent alors entre crochets.
// Rien n'est inventé : une phrase automatique ne fait que décrire un chiffre calculé.
"use strict";
const fs = require("fs"), path = require("path");
const G = require("./graphiques.js");

const MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];
const COURT = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
const mois = (m, court) => `${(court ? COURT : MOIS)[Number(m.slice(5, 7)) - 1]} ${m.slice(0, 4)}`;
const jour = (d) => `${Number(d.slice(8, 10)) === 1 ? "1er" : Number(d.slice(8, 10))} ${mois(d)}`;
const maj = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const n = (x) => Math.round(x).toString().replace(/\B(?=(\d{3})+$)/g, "\u202f");
const pct = (x) => (x === null || x === undefined ? "n. d." : `${Math.round(x) > 0 ? "+" : Math.round(x) < 0 ? "−" : ""}${Math.abs(Math.round(x))} %`);
const rond = (x) => (x >= 1e6 ? `${(x / 1e6).toFixed(2).replace(".", ",")} million${x >= 2e6 ? "s" : ""}` : n(Math.round(x / 1000) * 1000));
const rondDe = (x) => `${rond(x)} ${x >= 1e6 ? "de " : ""}`;
const s = (x) => (x > 1 ? "s" : "");
// Texte venu des données : aucun balisage ne doit être interprété.
const net = (t) => String(t).replace(/\*\*|__/g, "").replace(/\[/g, "(").replace(/\]/g, ")");
const cite = (t) => `« ${net(t)} »`;
const enListe = (l) => (l.length < 2 ? l.join("") : `${l.slice(0, -1).join(", ")} et ${l.at(-1)}`);

function sens(x) {
  if (x === null || x === undefined) return { verbe: "ne peut pas être comparée", nom: "l’évolution" };
  if (x <= -3) return { verbe: "recule", nom: "cette baisse" };
  return x >= 3 ? { verbe: "progresse", nom: "cette hausse" } : { verbe: "est stable", nom: "cette stabilité" };
}

/** Les tableaux se numérotent dans l’ordre du document, quelle que soit la place d’une partie. */
function numeroter(blocs) {
  let i = 0;
  for (const b of blocs) if (b.title && /^Tableau \d+\./.test(b.title)) b.title = b.title.replace(/^Tableau \d+/, `Tableau ${++i}`);
  return blocs;
}

/** Le rapport répond à cinq questions, dans cet ordre et sans recouvrement. Chaque partie est rangée sous la sienne. */
const PARTIES = [["contexte", /^Le contexte/], ["demande", /^(L’évolution des recherches|Les sous-thèmes|Les territoires)/], ["mots", /^(Les mots des|De l’information)/],
  ["reponses", /^(Qui capte|Les réponses de l’IA)/], ["reference", /^(Trois lectures|L’actualité)/], ["retenir", /^(Les enseignements|Les évolutions à suivre)/], ["methode", /^Méthode/]];
const QUESTIONS = (legal) => ({ contexte: "D’où part-on ?", demande: "Que cherchent les internautes ?", mots: "Avec quels mots ?", reponses: "Que trouvent-ils en réponse ?",
  reference: legal ? "Que dit le droit ?" : "Que disent les sources officielles ?", retenir: "Que faut-il retenir ?", methode: "Comment ces chiffres sont-ils obtenus ?" });

/** Range les parties, puis numérote les tableaux dans leur nouvel ordre. */
function ranger(blocs) {
  const sections = [];
  for (const b of blocs) (b.h1 ? sections[sections.push([]) - 1] : sections.at(-1)).push(b);
  const rang = (x) => {
    const i = PARTIES.findIndex(([, motif]) => motif.test(x[0].h1));
    if (i < 0) throw new Error(`partie sans question : ${x[0].h1}`);
    x[0].partie = PARTIES[i][0];
    return i;
  };
  return numeroter(sections.map((x) => [rang(x), x]).sort((a, b) => a[0] - b[0]).flatMap(([, x]) => x));
}

const gros = (x) => (x >= 1e6 ? `${(x / 1e6).toFixed(1).replace(".", ",")} million${x >= 2e6 ? "s" : ""}` : rond(x));
const dePlus = (x) => (x >= 1e6 ? "de " : "");

/** Titre de couverture : le thème, puis le fait mesuré le plus parlant. */
function titre(nom, p) {
  const theme = nom.replace(/^(les? |la |l[’'])/i, "").replace(/^./, (c) => c.toUpperCase()), e = p.evolution;
  if (e === null || Math.abs(e) < 3 || !p.avant) return `${theme} : ${gros(p.total)} ${dePlus(p.total)}recherches précises en un an`;
  const k = [2, 3, 4, 5, 10].find((i) => Math.abs(-e - 100 / i) <= 1.5);
  if (k) return `${theme} : 1 recherche précise sur ${k} a disparu en un an`;
  if (e >= 90) return `${theme} : ${(1 + e / 100).toFixed(1).replace(".", ",")} fois plus de recherches précises en un an`;
  return `${theme} : ${pct(e)} de recherches précises en un an`;
}

/** Enseignements généraux : [leçon, chiffre qui la fonde, ce que cela éclaire]. Des constats, jamais un conseil commercial.
 *  Le résumé de la page 2 reprend les cinq premiers. */
function enseignementsGeneraux(d, droit, classes, forts, etude) {
  const v = d.visibilite, t = d.territoires, cl = d.client, p = d.precises, u = d.seul, l = [];
  if (p.evolution !== null && Math.abs(p.evolution) >= 3) {
    const baisse = p.evolution < 0, inverse = u && u.evolution !== null && Math.abs(u.evolution) >= 20 && u.evolution < 0 !== baisse;
    l.push([`Les recherches précises ${baisse ? "reculent" : "progressent"}${inverse ? `, le mot seul ${baisse ? "s’envole" : "recule"}` : ""}.`,
      `${maj(gros(p.total))} ${dePlus(p.total)}recherches précises en douze mois, contre ${gros(p.avant)} (${pct(p.evolution)}).${inverse ? ` Le mot ${cite(u.mot)} tapé seul passe de ${rond(u.avant)} à ${rond(u.apres)} par mois.` : ""}`,
      inverse ? "La demande a pu changer de forme autant que de volume." : `${n(baisse ? p.baisse : p.n - p.baisse)} formulations sur ${n(p.n)} vont dans ce sens.`]);
  }
  if (classes.length > 2) {
    const part = Math.round(classes[0].part + classes[1].part);
    l.push([part >= 50 ? "Deux sujets portent l’essentiel de la demande." : "La demande est dispersée.", `${cite(classes[0].nom)} et ${cite(classes[1].nom)} réunissent ${part} % des recherches.`,
      part >= 50 ? "Les autres sujets se partagent le reste." : "Aucune question ne domine à elle seule."]);
  }
  if (cl && cl.vecu) l.push(["Une partie des internautes raconte une situation, pas une notion.", `${n(cl.vecu)} expression${s(cl.vecu)} sur ${n(cl.gardees)} ${cl.vecu > 1 ? "sont familières ou écrites" : "est familière ou écrite"} à la première personne.`,
    etude ? `Dans l’enquête du CNB, ${etude.specialites} des personnes ont eu du mal à comprendre les spécialités des avocats.` : "Le mot du professionnel n’est pas toujours celui de la recherche."]);
  const co = d.conseil, bra = etude?.branches[d.theme.branche];
  if (co?.branche && co.types.conseil.part < 1) l.push(["Le professionnel semble se chercher par matière.", `Les recherches collectées sur ${d.theme.sujet} n’en demandent presque jamais un, mais ${n(co.branche.mois)} recherches par mois le font en ${d.theme.branche}.`,
    bra ? `Dans l’enquête du CNB, ${bra.specialiste} des personnes concernées dans ce domaine cherchaient un avocat spécialisé.` : "S’informer et chercher un professionnel paraissent être deux moments distincts."]);
  if (droit?.ia) l.push(["L’IA connaît la règle, moins bien l’exception.", `${droit.ia.bilan[0]} affirmations contrôlées sur ${droit.ia.bilan.reduce((a, b) => a + b)} sont exactes, ${droit.ia.bilan[1]} sont incomplètes.`,
    etude ? `Or son usage avant de consulter est passé de ${etude.ia.de} (${etude.ia.debut}) à ${etude.ia.a} (${etude.ia.fin}) selon l’enquête du CNB.` : "Une réponse juste en général peut être fausse pour un cas particulier."]);
  const mesures = classes.filter((x) => x.evolution !== null).sort((a, b) => b.evolution - a.evolution);
  if (mesures.length > 1 && mesures[0].evolution - mesures.at(-1).evolution >= 5)
    l.push(["La moyenne cache des écarts.", `${cite(mesures[0].nom)} est à ${pct(mesures[0].evolution)} et ${cite(mesures.at(-1).nom)} à ${pct(mesures.at(-1).evolution)}.`, "Chaque question suit son propre rythme."]);
  if (v) {
    const cites = v.sites.filter((x) => x.ia), sans = cites.filter((x) => !x.google);
    if (sans.length) l.push(["Google et l’IA ne montrent pas les mêmes sources.", `${n(sans.length)} site${s(sans.length)} sur les ${n(cites.length)} cités par l’IA n’apparai${sans.length > 1 ? "ssen" : ""}t pas dans les dix premiers résultats de Google.`, "L’information lue dépend de l’endroit où l’internaute la lit."]);
  }
  if (forts.length) l.push(["La demande suit un rythme annuel.", `Les recherches culminent en ${enListe(forts)}.`, "Une comparaison d’un mois à l’autre doit en tenir compte."]);
  if (t && t.premiers[0].taux >= 1.5 * t.moyenne) l.push(["La demande n’est pas la même partout.", `${t.premiers[0].nom} cherche ${(t.premiers[0].taux / t.moyenne).toFixed(1).replace(".", ",")} fois plus que la moyenne, à population égale.`, "La donnée ne dit pas pourquoi."]);
  return l.slice(0, 8);
}

/** Lecture d’un sous-thème, [en bref, en détail] : son poids et son évolution comparée à l’ensemble. */
function enseignement(x, premier, ensemble) {
  const ecart = x.evolution === null || ensemble === null ? 0 : x.evolution - ensemble;
  const rang = premier ? "Première question" : x.part >= 15 ? "Question centrale" : "Question secondaire";
  const rythme = x.evolution === null || ensemble === null ? "évolution non mesurable" : ecart <= -5 ? (x.evolution < 0 ? "recule plus que l’ensemble" : "progresse moins que l’ensemble") : ecart >= 5 ? (x.evolution < 0 ? "recule moins que l’ensemble" : "progresse plus que l’ensemble") : "au rythme de l’ensemble";
  return [premier ? `Première question, ${rythme}` : maj(rythme), `${rang} des internautes, ${rythme}.`];
}

/** Nom français du pays d'après son code ISO. */
const nomPays = (p) => {
  try { return new Intl.DisplayNames(["fr"], { type: "region" }).of(p.pays_iso) || p.pays_nom; } catch { return p.pays_nom; }
};

/** Enquête externe qui éclaire le contexte, si elle existe pour ce secteur et ce pays. */
function chargerEtude(secteur, pays) {
  const fichier = path.join(__dirname, "etudes", `${secteur}-${pays}.js`);
  return /^[a-z0-9-]{1,60}$/.test(secteur) && fs.existsSync(fichier) ? require(fichier) : null;
}

// d.secteur : profil de secteurs.json (vocabulaire, référence de contrôle, destinataires).
function construire(d, droit) {
  const x0 = d.secteur, ref = x0.ref, epreuve = x0.epreuve || `du ${ref}`, legal = x0.cle === "droit", france = d.pays.pays_code === 2250, pays = nomPays(d.pays);
  // Vocabulaire : « internautes », avec le pays et le thème ; jamais « client ».
  const internautes = france ? "internautes en France" : `internautes (${pays})`, sujet = d.theme.sujet;
  const src = `Source : Vantedge Legal Intelligence, volumes de recherche Google (${pays}), relevé du ${jour(d.collecte.jour)}.`;
  const hors = d.ecartes.length ? ` Hors ${enListe(d.ecartes.map((e) => cite(e.mot)))}, au volume anormal.` : "";
  const derniere = d.annees.at(-1), avant = d.annees.at(-2), tendance = derniere.evolution ?? d.ensemble.evolution;
  const classes = d.sous_themes.filter((x) => x.cle !== "autres");
  const tete = classes[0] || d.sous_themes[0];
  const forts = d.saison ? d.saison.map((v, i) => [v, MOIS[i]]).filter(([v]) => v >= 110).map(([, m]) => m) : [];
  const v = d.visibilite, t = d.territoires, ia = droit?.ia;
  const nb = v ? v.recherches.length : 0;
  const perime = droit && droit.valableJusquau < d.genere_le;
  const figures = {};
  const periode = `${mois(d.debut)} à ${mois(d.fin)}`;

  const legalQ = QUESTIONS(legal), etude = chargerEtude(x0.cle, d.pays.pays_code), p = d.precises, u = d.seul;
  const inverse = u && u.evolution !== null && p.evolution !== null && Math.abs(u.evolution) >= 20 && Math.abs(p.evolution) >= 3 && u.evolution < 0 !== p.evolution < 0;
  const definition = `Une recherche « précise » associe le thème à au moins un autre mot, comme ${cite(tete.tete[0].mot)}.`;

  /* Le contexte : situation, ce qui change, question */
  const bra = etude?.branches[d.theme.branche];
  const blocs = [
    { h1: "Le contexte" },
    { lead: etude ? "Un problème juridique crée une urgence. Avant de consulter, une partie des personnes cherche d’abord à comprendre seule." : `Avant de s’adresser à un professionnel, une partie des ${internautes} cherche d’abord à comprendre seule.` },
    ...(perime ? [{ box: { kind: "alerte", title: "Partie juridique à revérifier", text: [`Le droit a été vérifié le ${jour(droit.verifieLe)} et n’était garanti que jusqu’au ${jour(droit.valableJusquau)}. Les textes et les échéances doivent être relus avant tout usage.`] } }] : []),
    ...(etude ? [{ h2: "Ce que l’on sait déjà" }, { table: { head: ["Ce que montre l’enquête du CNB", "Part", "Base et page"], w: [52, 12, 36], right: [1], rows: [...etude.reperes, ...(bra?.reperes || [])] }, title: "Tableau 1. Avant de consulter un avocat",
      src: `Source : ${etude.source}. Base : ${etude.base}. ${etude.reserve}` }] : []),
    { h2: "Ce qui change" }, { ul: [
      `**Les recherches précises :** ${gros(p.total)} en douze mois${p.evolution === null ? "" : `, ${pct(p.evolution)} sur un an`}. ${definition}`,
      ...(u ? [`**Le thème tapé seul :** ${cite(u.mot)} passe de ${rond(u.avant)} à ${rond(u.apres)} recherches par mois.`] : []),
      ...(etude ? [`**L’intelligence artificielle :** son usage avant de consulter passe de ${etude.ia.de} en ${etude.ia.debut} à ${etude.ia.a} en ${etude.ia.fin} (même enquête, p. ${etude.ia.page}).`] : [])] },
    { h2: "La question" }, `Comment évoluent les recherches des ${internautes} sur ${sujet}, et que disent-elles de leurs besoins d’information ?`,
    { box: { title: "Ce que ce rapport apporte", text: [`Un éclairage sur l’évolution des recherches faites sur Google. Il décrit ce que les ${internautes} cherchent, les mots qu’ils emploient et les réponses qu’ils trouvent.`, "Il ne propose pas de stratégie commerciale : chacun reste libre de l’usage qu’il fait de ces constats."] } },
  ];

  /* La demande */
  figures.f1 = G.courbe(d.serie, { mois, rupture: d.rupture });
  blocs.push(
    { h1: "L’évolution des recherches" },
    { lead: derniere.evolution === null ? "L’historique ne permet pas encore de mesurer une tendance." : `Sur les douze derniers mois, le volume des formulations suivies ${sens(tendance).verbe} : ${pct(tendance)} par rapport à l’année précédente.` },
    { fig: "f1", title: `Figure 1. Recherches mensuelles sur ${d.theme.sujet}`, sub: `Somme de ${n(d.constantes)} formulations suivies sans interruption, ${periode}`, src: src + hors },
    { table: { head: [`Douze mois terminés en ${MOIS[Number(d.fin.slice(5)) - 1]}`, "Recherches", "Évolution"], w: [50, 25, 25], right: [1, 2],
      rows: d.annees.map((a) => [a.annee, n(a.total), a.note || pct(a.evolution)]) }, title: "Tableau 1. Total annuel à périmètre constant",
      src: d.rupture ? `La série change brusquement de niveau en ${mois(d.rupture)}. Ce saut peut venir de la méthode de Google : les années qu’il touche ne sont pas comparées.` : "Même liste de formulations chaque année." },
    { h2: `Comment interpréter ${sens(tendance).nom}` },
    { ul: [`**Ce qui est établi :** l’évolution des recherches sur des formulations identiques d’une année à l’autre.`,
      `**Ce qui est plausible :** les internautes formulent leur question autrement, ou obtiennent leur réponse d’un assistant ou d’un résumé par IA.${etude ? ` L’usage de l’IA avant de consulter ${etude.ia.verbe} entre ${etude.ia.debut} et ${etude.ia.fin} selon l’enquête du CNB, sans que cela prouve un lien.` : ""}`,
      `**Ce que les données ne disent pas :** si le nombre ${x0.unites} évolue. Il faut pour cela d’autres statistiques.`] });
  if (inverse) blocs.push({ box: { kind: "cle", title: `Le mot ${cite(u.mot)} tapé seul est compté à part`, text: [`Il passe de ${rond(u.avant)} à ${rond(u.apres)} recherches par mois, à l’inverse des recherches précises. ${u.ecarte ? "Ce volume anormal est écarté des totaux et des courbes." : ""}`,
    "Deux explications sont possibles : des recherches plus courtes, ou un regroupement de formulations par Google. Les données ne permettent pas de trancher. Il ne faut donc pas conclure que l’intérêt pour le sujet a baissé d’autant."] } });
  if (d.saison) {
    figures.f2 = G.saison(d.saison);
    blocs.push({ h2: "La saison de la demande", page: true },
      { fig: "f2", title: "Figure 2. Indice mensuel des recherches", sub: "Moyenne des trois dernières années, 100 = mois moyen. En foncé, les mois à 110 ou plus", src: `${src} Une tendance forte déforme légèrement l’indice.` });
  }
  if (d.scenarios) blocs.push({ h2: "Les douze prochains mois" }, "Ces scénarios sont des repères de travail, pas des prévisions.",
    { table: { head: ["Scénario", "Hypothèse", "Recherches sur douze mois"], w: [16, 56, 28], right: [2], rows: [
      ["Stabilisation", `Le niveau de ${mois(d.scenarios.mois[0])} à ${mois(d.scenarios.mois[1])} se maintient, corrigé de la saison`, `Environ ${rond(d.scenarios.stabilisation)}`],
      ...(d.scenarios.poursuite === null ? [] : [["Poursuite", `L’évolution de ${pct(derniere.evolution)} se répète`, `Environ ${rond(d.scenarios.poursuite)}`]])] } });

  /* Les sous-thèmes */
  const an = Object.keys(d.serie).at(-12);
  figures.f3 = G.barres(d.sous_themes.map((x) => ({ nom: x.nom, valeur: x.mois, pale: x.cle === "autres" })), { gauche: 270 });
  blocs.push({ h1: "Les sous-thèmes" },
    { lead: classes.length > 1 ? `${classes[0].nom} arrive en tête, devant ${classes[1].nom.charAt(0).toLowerCase()}${classes[1].nom.slice(1)}.` : `${tete.nom} arrive en tête.` },
    { fig: "f3", title: "Figure 3. Recherches mensuelles moyennes par sous-thème", sub: `${maj(mois(an))} à ${mois(d.fin)}, formulations comparables sur deux ans`,
      src: `${src} ${n(d.comparables)} formulations, chacune classée dans un seul sous-thème d’après ses mots.${hors}` },
    { table: { head: ["Sous-thème", "Recherches par mois", "Évolution sur un an"], w: [50, 25, 25], right: [1, 2], total: true, rows: [
      ...d.sous_themes.map((x) => [x.nom, n(x.mois), pct(x.evolution)]),
      ["Ensemble", n(d.ensemble.mois), pct(d.ensemble.evolution)]] }, title: "Tableau 2. Poids et évolution" });
  if (d.hausses.length) blocs.push({ h2: "Ce qui progresse", page: true }, "Ces formulations montent. Elles demandent une lecture prudente : un pic isolé n’est pas une tendance.",
    { table: { head: ["Formulation", "Il y a un an", "Aujourd’hui", "Lecture"], w: [34, 14, 14, 38], right: [1, 2], rows: d.hausses.map((h) => [net(maj(h.mot)), n(h.avant), n(h.apres),
      `${h.ecarte ? "Volume anormal, écarté des totaux. " : h.ponctuel ? "Pic isolé ou recherche nouvelle. " : "Hausse sur l’année. "}Sommet : ${n(h.pic.volume)} en ${mois(h.pic.mois)}${h.pic.mois === d.fin ? "" : `, puis ${n(h.pic.dernier)} en ${mois(d.fin)}`}`]) },
      title: "Tableau 3. Recherches mensuelles moyennes en hausse", src: `${src} Au moins 100 recherches par mois et 20 % de hausse. Un pic est constaté, sa cause n’est pas établie.` });

  /* Les mots des internautes */
  const cl = d.client;
  blocs.push({ h1: `Les mots des ${internautes} sur ${sujet}` });
  if (cl) {
    const dits = new Set();
    const confusion = (e) => {
      const texte = e.terme_pro && droit?.confusions?.[e.terme_pro.toLowerCase()];
      if (!texte) return `[À préciser par ${x0.relecteur}]`;
      if (dits.has(e.terme_pro)) return "Même risque, expliqué plus haut";
      dits.add(e.terme_pro);
      return texte;
    };
    const preuve = (e) => (e.page_url ? `${net(e.page_url.replace(/^https?:\/\/(www\.)?/, "").split("/")[0])}, rang ${e.page_rang}` : `${e.pages_theme} pages sur ${e.pages_vues}`);
    const premiere = cl.expressions[0];
    blocs.push({ lead: `Celui qui vit le problème ne connaît pas toujours son nom. ${n(cl.gardees)} expression${s(cl.gardees)} des ${internautes} ${cl.gardees > 1 ? "mènent" : "mène"} dans Google à des pages sur ${sujet}${cl.sans_theme === cl.gardees ? `. ${cl.gardees > 1 ? "Aucune" : "Elle"} n’emploie ${cl.gardees > 1 ? "" : "pas "}de mot commençant par` : cl.sans_theme ? `, dont ${n(cl.sans_theme)} sans employer de mot commençant par` : ""}${cl.sans_theme ? ` ${enListe(d.theme.mots.map(cite))}` : ""}.` },
      { table: { plain: true, head: ["Ce que tapent les internautes", "Recherches par mois", "Terme professionnel le plus proche", "Risque de confusion", "Preuve dans Google"], w: [24, 12, 18, 29, 17], right: [1],
        rows: cl.expressions.map((e) => [`**${net(maj(e.expression))}**`, e.volume === null ? "Non publié" : n(e.volume), e.terme_pro ? net(maj(e.terme_pro)) : "À préciser", confusion(e), preuve(e)]) },
        title: `Tableau 3. Des mots des ${internautes} au terme professionnel`,
        src: `Source : Vantedge Legal Intelligence, volumes Google Ads et résultats Google (${pays}), relevé du ${jour(cl.jour)}. La preuve est la page du thème à laquelle mène l’expression, avec son rang, ou le nombre de pages du thème parmi les dix premières. Le terme le plus proche est celui qui mène aux mêmes pages. Ce rapprochement est à valider par ${x0.relecteur}.` },
      { h2: "Ce qu’il faut en retenir" }, { ul: [
        `**L’expression la plus recherchée du tableau :** ${cite(premiere.expression)}${premiere.volume ? `, ${n(premiere.volume)} recherches par mois` : ""}.`,
        ...(cl.vecu ? [`**Mots familiers ou première personne :** ${n(cl.vecu)} expression${s(cl.vecu)} sur ${n(cl.gardees)}. L’internaute y raconte une situation, il ne cherche pas une notion. Les autres sont des questions pratiques.`] : []),
        ...(cl.termes.length ? [`**Terme professionnel le plus souvent rapproché :** ${cite(cl.termes[0][0])}, pour ${n(cl.termes[0][1])} expression${s(cl.termes[0][1])}.`] : []),
      ] },
      ...(cl.questions.length ? [{ h2: "Les questions que Google associe à ces mots" }, { ul: cl.questions.map(net) }] : []),
      { small: `Ces mots montrent ce qui préoccupe les ${internautes} sur ${sujet}. Ils ne prouvent pas ce que ceux-ci ressentent, et ${legal ? "un étudiant ou un employeur" : "un professionnel"} peut les employer aussi.` });
  } else blocs.push({ lead: `Les mots des ${internautes} sur ${sujet} n’ont pas encore été collectés.` }, "Pour remplir cette partie, lancez « Collecter les mots des internautes » dans la console, avec le même pays et le même thème, puis générez de nouveau le rapport.");

  /* De l'information au conseil */
  const co = d.conseil, exemples = (x) => (x.tete.length ? enListe(x.tete.slice(0, 2).map((q) => cite(q.mot))) : "Aucune");
  if (co) {
    const { information, outil, conseil } = co.types, b = co.branche, part = (x) => (x.n && x.part < 1 ? "< 1 %" : `${Math.round(x.part)} %`);
    const ligne = (nom, x) => [nom, n(x.mois), part(x), x.n ? pct(x.evolution) : "n. d.", exemples(x)];
    const colonnes = { head: ["Ce qui est demandé", "Recherches par mois", "Part", "Évolution sur un an", "Exemples"], w: [27, 14, 9, 14, 36], right: [1, 2, 3] };
    blocs.push({ h1: "De l’information au conseil" },
      { lead: `Sur ${sujet}, les ${internautes} cherchent d’abord à comprendre : ${part(information)} des recherches demandent une information${outil.n ? `, ${part(outil)} un calcul ou un modèle` : ""}.` },
      { table: { ...colonnes, rows: [ligne("Une information", information), ligne("Un calcul, un modèle ou une lettre", outil), ...(co.mesure ? [ligne("Un professionnel ou un conseil", conseil)] : [])] },
        title: `Tableau 3. Ce que demandent les recherches sur ${sujet}`, src: `${src} Classement automatique d’après les mots. Une recherche sans mot d’outil ni de professionnel est comptée comme une demande d’information.` });
    if (b) blocs.push({ h2: `La demande de conseil en ${d.theme.branche}` },
      `${conseil.part < 1 ? `La demande de professionnel existe, mais elle s’exprime autrement : par la matière plutôt que par le problème vécu. ` : ""}Les ${internautes} font ${n(b.mois)} recherches par mois pour trouver un professionnel ou un conseil en ${d.theme.branche} (${pct(b.evolution)} sur un an).`,
      { table: { ...colonnes, rows: [["Un professionnel, sans précision", "general"], ["Un professionnel dans une ville", "ville"], ["Un conseil gratuit ou une aide", "gratuit"], ["Le prix", "prix"]].filter(([, g]) => b.groupes[g].n).map(([nom, g]) => ligne(nom, b.groupes[g])) },
        title: `Tableau 3. Recherches d’un professionnel ou d’un conseil en ${d.theme.branche}`, src: `${src} ${n(b.n)} formulations, sans les recherches sur les salaires, les métiers ou les avis.${b.pics.length ? ` Pic isolé ramené au niveau habituel : ${enListe(b.pics.map((p) => `${cite(p.mot)}, ${n(p.volume)} en ${mois(p.mois)}`))}.` : ""}` },
      { box: { title: "Ce qu’il ne faut pas en conclure", text: [`Ces recherches portent sur tout le ${d.theme.branche}. Elles ne s’ajoutent pas à celles sur ${sujet} et rien ne dit combien en viennent.`, "La collecte peut aussi avoir manqué des expressions qui associent le thème et un professionnel."] } });
    else if (co.mesure) blocs.push({ small: "La demande de professionnel au-delà du thème n’a pas été mesurée pour ce rapport." });
  }

  /* Trois lectures */
  const avecFiche = droit ? classes.filter((x) => droit.fiches[x.cle]) : classes.slice(0, 4);
  const sansFiche = droit ? classes.filter((x) => !droit.fiches[x.cle]) : [];
  blocs.push({ h1: "Trois lectures par sous-thème" }, { lead: `La donnée dit ce que les ${internautes} demandent. Le ${ref} donne le cadre de la réponse.` });
  if (!droit) blocs.push({ guide: legal ? "Les données sont remplies. Un juriste complète le droit positif, avec l’article ou la décision et son lien, puis le commentaire." : `Les données sont remplies. ${maj(x0.relecteur)} complète le ${ref}, avec sa source et son lien, puis le commentaire.` });
  for (const x of avecFiche) blocs.push({ h2: x.nom }, { trois: { ref: `Le ${ref}`,
    donnee: `${n(x.mois)} recherches par mois, ${pct(x.evolution)} sur un an. Les plus demandées : ${enListe(x.tete.map((q) => `${cite(q.mot)} (${n(q.mois)})`))}.`,
    droit: droit?.fiches[x.cle].droit || [`[${legal ? "Règle" : "Repère"} en une phrase] ([${x0.source}, avec lien]).`, "[Exception ou évolution récente] ([source])."],
    commentaire: droit?.fiches[x.cle].commentaire || "[Ce que nous déduisons. Séparer le fait, l’analyse et l’hypothèse.]" } });
  if (sansFiche.length) blocs.push({ small: `Non commenté en droit dans cette édition : ${enListe(sansFiche.map((x) => x.nom.toLowerCase()))}.` });

  /* Territoires */
  blocs.push({ h1: "Les territoires" });
  const absence = "Aucune mesure par territoire n’a été collectée pour ce thème.";
  if (t) {
    const p = t.premiers[0], rapport = p.taux / t.moyenne;
    figures.f4 = G.barres(t.premiers.map((x) => ({ nom: x.nom, valeur: x.taux })), { gauche: 210, repere: { valeur: t.moyenne, nom: `Ensemble : ${n(t.moyenne)}` } });
    blocs.push({ lead: `${p.nom} se détache : ${rapport.toFixed(1).replace(".", ",")} fois la moyenne. ${t.premiers[1].nom} et ${t.premiers[2].nom} suivent.` },
      { fig: "f4", title: `Figure 4. Recherches mensuelles de ${cite(t.mot)}`, sub: `Pour 100 000 habitants, les douze premiers des ${t.nombre} départements mesurés`,
        src: "Source : Vantedge Legal Intelligence, volumes estimés Google par département et populations communales. Les volumes Google sont arrondis par paliers." },
      { ul: [`**${p.nom}** représente ${Math.round(p.part_volume)} % des recherches pour ${Math.round(p.part_population)} % de la population. La donnée ne dit pas qui cherche.`,
        ...(t.villes.length ? [`**Dans les grandes villes** : ${enListe(t.villes.map((x) => `${x.nom} (${n(x.taux)})`))} recherches pour 100 000 habitants.`] : []),
        ...(t.bas.length ? [`**Départements d’un million d’habitants ou plus où l’on cherche le moins** : ${enListe(t.bas.map((x) => `${x.nom} (${n(x.taux)})`))}.`] : [])] },
      { box: { title: "Comment lire ces écarts", text: ["À population égale, les internautes sont plus actifs dans les territoires en tête. La donnée ne dit pas pourquoi, ni combien de personnes sont concernées.", "Les chiffres des villes sont compris dans ceux de leur département. Ils ne s’additionnent pas."] } });
  } else if (!france) blocs.push({ lead: absence }, "Le découpage automatique par département n’existe que pour la France. Ailleurs, des villes peuvent être mesurées une à une au lancement d’une collecte ; leurs volumes se lisent dans BigQuery.");
  else blocs.push({ lead: absence }, "Le découpage par département se demande au lancement d’une collecte Famille A dans la console. Cette partie se remplira au prochain rapport.");

  /* Visibilité */
  blocs.push({ h1: "Qui capte l’attention" });
  if (v) blocs.push(
    { lead: `Sur ${nb} recherche${s(nb)} type${s(nb)} observée${s(nb)} (${v.lieu}), ${v.sites.length} sites se partagent les dix premiers résultats de Google et les citations de l’IA.` },
    { table: { head: ["Site", "Nature", "Google : recherches où il est dans les dix premiers", "IA : recherches où il est cité"], w: [34, 24, 21, 21], right: [2, 3],
      rows: v.sites.slice(0, 12).map((x) => [net(x.site), x.famille ? maj(net(x.famille)) : "À classer", `${x.google} sur ${nb}`, `${x.ia} sur ${nb}`]) }, title: "Tableau 4. Présence dans Google et dans les réponses de l’IA",
      src: `Source : Vantedge Legal Intelligence, ${v.passages} passage${s(v.passages)}, ${v.jours[0] === v.jours[1] ? `le ${jour(v.jours[0])}` : `du ${jour(v.jours[0])} au ${jour(v.jours[1])}`}, localisation ${v.lieu}. Présentation descriptive, sans jugement sur la qualité des sites ou ${x0.acteurs}.` },
    { h2: "Ce qu’il faut en retenir" }, { ul: [
      `**Cités par l’IA sans être classés :** ${enListe(v.sites.filter((x) => x.ia && !x.google).slice(0, 4).map((x) => net(x.site))) || "aucun site"}.`,
      `**Classés sans être cités par l’IA :** ${enListe([...v.sites].sort((a, b) => b.google - a.google).filter((x) => x.google && !x.ia).slice(0, 4).map((x) => net(x.site))) || "aucun site"}.`,
      "**Être bien classé ne garantit pas d’être cité.** Les deux présences se mesurent séparément."] },
    { small: `Recherches observées : ${v.recherches.map(net).join(" ; ")}.` });
  else blocs.push({ lead: "Aucune étude de visibilité ne porte encore sur ce thème." }, "Pour remplir cette partie, lancez un relevé Vantedge dans la console avec des recherches de ce thème, puis générez de nouveau le rapport.");

  /* Contrôle de l'IA */
  blocs.push({ h1: `Les réponses de l’IA à l’épreuve ${epreuve}` });
  const definitions = { ul: [legal ? "**Exacte :** conforme au texte ou à la fiche officielle." : "**Exacte :** conforme à la source officielle.", "**Incomplète :** vraie en principe, mais une condition ou une exception importante manque.", legal ? "**Inexacte :** contraire au texte sur un point précis." : "**Inexacte :** contraire à la source sur un point précis."] };
  if (ia) {
    const total = ia.bilan.reduce((a, b) => a + b);
    figures.f5 = G.parts([["Exactes", ia.bilan[0], "#1e5b4b"], ["Incomplètes", ia.bilan[1], "#9a6a12"], ["Inexactes", ia.bilan[2], "#8e1b2e"]]);
    const recent = v && v.reponses.some((r) => r.jour > ia.releveLe);
    blocs.push({ lead: ia.lead },
      ...(recent ? [{ box: { kind: "alerte", title: "Des réponses plus récentes existent", text: [`Ce contrôle porte sur les réponses du ${jour(ia.releveLe)}. Les réponses relevées depuis n’ont pas été contrôlées.`] } }] : []),
      { fig: "f5", title: `Figure 5. Résultat du contrôle de ${total} affirmations`, src: `Source : Vantedge Legal Intelligence, réponses relevées le ${jour(ia.releveLe)}. Les affirmations ont été choisies pour leur portée pratique : ce n’est pas un taux d’erreur général de l’IA.` },
      definitions, { h2: "Ce que l’IA dit mal, ou ne dit pas" },
      { table: { plain: true, head: ["Ce que dit la réponse", "Ce que dit le droit positif", "Verdict", "Risque pour le lecteur"], w: [30, 39, 11, 20], rows: ia.ecarts }, title: "Tableau 5. Les affirmations à corriger ou à compléter" },
      { h2: "Ce que l’IA dit juste", page: true },
      { table: { plain: true, head: ["Sujet", "Affirmations exactes", "Texte de contrôle"], w: [16, 56, 28], rows: ia.exactes }, title: "Tableau 6. Les affirmations exactes" },
      { box: { kind: "cle", title: "Notre lecture", text: ia.lecture } });
  } else if (v && v.reponses.length) blocs.push(
    { lead: `${v.reponses.length} réponse${s(v.reponses.length)} de l’IA à contrôler. Aucun verdict n’est donné tant qu’${x0.relecteur} ne les a pas comparées ${legal ? "au texte" : `au ${ref}`}.` },
    definitions, { guide: `Lire la réponse complète dans l’onglet Visibilité de la console. Vérifier chaque affirmation dans ${legal ? "le texte officiel" : "la source officielle"}, puis remplacer « À vérifier ».` },
    { table: { plain: true, head: ["Recherche", "Début de la réponse", `Ce que dit le ${ref}`, "Verdict"], w: [20, 42, 26, 12], rows: v.reponses.map((r) => [`${net(maj(r.requete))} (${r.surface})`, net(r.extrait), legal ? "[Règle, article et lien]" : "[Repère, source et lien]", "À vérifier"]) }, title: "Tableau 5. Réponses à contrôler", src: `Réponses relevées jusqu’au ${jour(v.jours[1])}.` });
  else blocs.push({ lead: "Aucune réponse de l’IA n’a été relevée pour ce thème." }, "Cette partie se remplira après un relevé de visibilité sur le thème.");

  /* Actualité, plan */
  blocs.push({ h1: `L’actualité du ${ref}` });
  if (droit) blocs.push({ lead: droit.actualite.lead }, { table: { head: ["Sujet", `État au ${jour(droit.verifieLe)}`, "Ce que cela change"], w: [24, 46, 30], rows: droit.actualite.points }, title: "Tableau 7. Points à surveiller" },
    { h2: "Décisions à connaître" }, { ul: droit.actualite.decisions }, { box: { title: "Le lien avec la demande", text: droit.actualite.lien } });
  else blocs.push({ guide: legal ? "Lire les textes et les décisions eux-mêmes, jamais un résumé seul." : "Lire les sources elles-mêmes, jamais un résumé seul." },
    { table: { head: ["Sujet", "État au [date]", "Ce que cela change"], w: [24, 46, 30], rows: [1, 2, 3].map((i) => [`[Sujet ${i}]`, "[En vigueur, à venir ou en discussion, avec lien]", "[Effet]"]) }, title: "Tableau 7. Points à surveiller" },
    { h2: x0.publications }, { ul: [x0.publication] });
  /* Enseignements */
  const lecons = enseignementsGeneraux(d, droit, classes, forts, etude);
  const ligne = ([a, b, c]) => `**${a}** ${b} ${c}`;
  if (lecons.length || classes.length) {
    blocs.push({ h1: "Les enseignements à retenir" }, { lead: `Ce que les recherches des ${internautes} apprennent sur ${sujet}, dans l’ensemble puis sous-thème par sous-thème.` },
      ...(lecons.length ? [{ h2: "Les enseignements généraux" }, { n: 3, ol: lecons.map(ligne) }] : []),
      { box: { title: "Ce qu’il ne faut pas en conclure", text: [`Une recherche exprime une question, pas un dossier : ces chiffres ne disent rien du nombre ${x0.unites}. Un sujet peu cherché peut rester décisif pour la personne concernée.`] } },
      ...(classes.length ? [{ h2: "Un enseignement par sous-thème", page: true },
        ...(droit ? [] : [{ guide: `La lecture des données est automatique. ${maj(x0.relecteur)} complète l’enseignement tiré du ${ref}.` }]),
        { table: { plain: true, head: ["Sous-thème", "Ce que montrent les données", "Ce qu’il faut en retenir"], w: [22, 26, 52], rows: classes.map((x, i) => [`**${x.nom}**`,
          `${Math.round(x.part) || "Moins de 1"} % des recherches, ${x.evolution === null ? "évolution non mesurable" : `${pct(x.evolution)} sur un an`}`,
          [enseignement(x, !i, d.ensemble.evolution)[1], droit ? droit.enseignements?.[x.cle] && `**Côté ${legal ? "droit" : ref} :** ${droit.enseignements[x.cle]}` : `[Enseignement tiré du ${ref}]`].filter(Boolean).join(" ")]) },
          title: "Tableau 8. L’enseignement de chaque sous-thème", src: `Lecture automatique : un sous-thème est central à partir de 15 % des recherches. Son évolution est comparée à celle de l’ensemble (${pct(d.ensemble.evolution)}), avec un écart d’au moins cinq points.` }] : []));
  }

  // Page 2 : le même contenu en bref, pour saisir l’essentiel avant le détail.
  const reculent = p.evolution !== null && p.evolution <= -3, progressent = p.evolution !== null && p.evolution >= 3;
  const conclusion = `${maj(`les ${internautes}`)} posent ${reculent ? "moins de" : progressent ? "davantage de" : "à peu près autant de"} questions précises sur ${sujet}${progressent || reculent ? "" : " qu’il y a un an"}${inverse ? `, mais tapent ${reculent ? "bien plus" : "moins"} souvent le mot seul` : ""}.`;
  const bref = [{ lead: conclusion }, { kpi: { items: [
      [p.evolution === null ? gros(p.total) : pct(p.evolution), p.evolution === null ? "recherches précises en un an" : "de recherches précises en un an"],
      inverse && u.apres > u.avant ? [`× ${(u.apres / u.avant).toFixed(1).replace(".", ",")}`, `pour ${cite(u.mot)} tapé seul`] : [`${Math.round(tete.part)} %`, `des recherches : ${tete.nom.charAt(0).toLowerCase()}${tete.nom.slice(1)}`],
      ia ? [`${ia.bilan[0]} sur ${ia.bilan.reduce((a, b) => a + b)}`, "affirmations de l’IA contrôlées sont exactes"] : [n(d.ensemble.mois), "recherches par mois, formulations comparables"]] } },
    ...(lecons.length ? [{ h2: `${maj(["", "une leçon", "deux leçons", "trois leçons", "quatre leçons", "cinq leçons"][Math.min(5, lecons.length)])} sur le thème` }, { n: 4, ol: lecons.slice(0, 5).map(ligne) }] : []),
    ...(classes.length ? [{ h2: "Par sous-thème" }, { table: { head: ["Sous-thème", "Part des recherches", "Évolution sur un an", "Lecture"], w: [28, 13, 14, 45], right: [1, 2],
      rows: classes.slice(0, 8).map((x, i) => [x.nom, x.part < 1 ? "< 1 %" : `${Math.round(x.part)} %`, pct(x.evolution), enseignement(x, !i, d.ensemble.evolution)[0]]) } }] : []),
    { small: `${definition} Une recherche exprime une question, pas un dossier.${lecons.length || classes.length ? " Les explications sont dans la partie « Les enseignements à retenir »." : ""}` }];

  blocs.push({ h1: "Les évolutions à suivre" }, { lead: "Ce qui peut confirmer ou modifier ces constats dans les prochains mois." },
    { table: { head: ["Échéance", "Ce qu’il faut observer", "Pourquoi"], w: [18, 44, 38], rows: droit?.suivi || [
      ["Chaque trimestre", `Le poids de ${cite(tete.nom)} dans les recherches`, "Première question des internautes"],
      ["[Date]", `[Changement attendu du ${ref}]`, "[Effet possible sur les recherches]"],
      ["Dans un an", "Les mêmes formulations, sur la même durée", "Mesurer la tendance à périmètre constant"]] }, title: "Tableau 9. Points d’observation" });

  /* Méthode */
  const mots = enListe(d.theme.mots.map(cite));
  blocs.push({ h1: "Méthode, limites et sources" }, { h2: "Les données" }, { ul: [
    `**Recherches :** collecte Vantedge du ${jour(d.collecte.jour)}. ${n(d.formulations)} formulations contenant un mot qui commence par ${mots} disposent d’un historique mensuel. Les variantes que Google compte ensemble ont été regroupées : il en reste ${n(d.uniques)}.`,
    `**Périmètre constant :** les évolutions ne comparent que des formulations présentes sur toute la période, soit ${n(d.constantes)} sur ${d.annees.length} ans et ${n(d.comparables)} sur deux ans.`,
    d.ecartes.length ? `**Exclusions :** volume au moins triplé en un an et pesant sur le total, sans explication établie : ${enListe(d.ecartes.map((e) => `${cite(e.mot)} (de ${n(e.avant)} à ${n(e.apres)} par mois)`))}.` : "**Exclusions :** aucune.",
    cl ? `**Mots des internautes :** ${n(cl.candidates)} expressions trouvées à partir de ${n(cl.pages)} pages professionnelles, des suggestions de Google et, s’il y a lieu, de propositions d’une IA ou de l’équipe. ${n(cl.gardees)} sont gardées, sans les variantes : elles mènent à l’une de ces pages, ou au moins trois des dix premières pages de Google portent sur le thème (${n(cl.verifiees)} vérifiées ainsi). Aucune proposition de l’IA n’est gardée sans recherche réelle constatée.` : "**Mots des internautes :** pas de collecte sur ce thème.",
    v ? `**Visibilité et IA :** ${v.passages} passage${s(v.passages)} de l’étude ${v.etude}, ${nb} recherche${s(nb)}, ${v.lieu}. Les réponses d’IA varient dans le temps et selon l’utilisateur.` : "**Visibilité et IA :** pas d’étude sur ce thème."] },
  { h2: "Les limites" }, { ul: ["Les volumes de Google sont des estimations arrondies par paliers. Un petit écart entre deux formulations n’a pas de sens.", "Google peut transférer un volume d’une formulation à une autre.",
    `Les recherches qui n’emploient pas ${mots} ne sont pas comptées dans les totaux${cl ? " ; une partie d’entre elles figure dans la partie « Les mots des " + internautes + " sur " + sujet + " »" : ""}.`, "Les sous-thèmes sont attribués automatiquement d’après les mots ; quelques classements peuvent être discutables."] },
  { h2: legal ? "Le contrôle juridique" : "Le contrôle des réponses" }, droit ? droit.sources : "[Sources lues, date de lecture, points non contrôlés.]",
  { box: { kind: "alerte", title: legal ? "Validation juridique requise" : "Validation par un spécialiste requise", text: [`${droit ? "Le contrôle est un travail documentaire." : legal ? "La partie juridique de ce brouillon reste à rédiger." : "La partie de contrôle de ce brouillon reste à rédiger."} ${maj(x0.relecteur)} doit relire ce rapport avant toute diffusion. Il informe ; il ne remplace pas ${x0.remplace}.`, "Relu par : ……………………………………   Qualité : ……………………………………   Date : ………………"] } },
  { sign: [`Observatoire des recherches ${x0.demande} sur Google`, `Édition du ${jour(d.genere_le)}`] });

  // Sommaire : chaque question porte sa réponse en une ligne.
  const cl2 = d.client, reponses = {
    demande: `${pct(p.evolution)} de recherches précises en un an. Première question : ${tete.nom.charAt(0).toLowerCase()}${tete.nom.slice(1)}.`,
    mots: [cl2?.vecu ? `${n(cl2.vecu)} expression${s(cl2.vecu)} sur ${n(cl2.gardees)} ${cl2.vecu > 1 ? "racontent" : "raconte"} une situation vécue ou familière.` : "", d.conseil ? `${Math.round(d.conseil.types.information.part)} % des recherches veulent comprendre.` : ""].filter(Boolean).join(" "),
    reponses: ia ? `${ia.bilan[0]} affirmations de l’IA contrôlées sur ${ia.bilan.reduce((a, b) => a + b)} sont exactes, ${ia.bilan[1]} sont incomplètes.` : v ? `${v.sites.length} sites se partagent la visibilité.` : "",
    reference: droit ? `${avecFiche.length} sous-thèmes commentés, ${droit.actualite.points.length} changements à surveiller.` : "",
  };
  const statut = droit ? "Essai, à valider par un juriste avant publication" : legal ? "Brouillon, partie juridique à rédiger" : "Brouillon, partie de contrôle à rédiger";
  return { figures, contenu: { genre: `Observatoire des recherches ${x0.demande} sur Google`, titre: titre(d.theme.nom, p), questions: legalQ, reponses,
    accroche: [`**${maj(gros(p.total))} ${dePlus(p.total)}recherches précises** en douze mois${p.avant ? `, contre ${gros(p.avant)} un an plus tôt` : ""}.${inverse ? ` À l’inverse, ${cite(u.mot)} tapé seul passe de ${rond(u.avant)} à ${rond(u.apres)} recherches par mois.` : ""}`, definition], sousTitre: `À travers leurs recherches Google : les questions que se posent les ${internautes}, les réponses qu’ils trouvent, et ce que ${legal ? "dit le droit" : "disent les sources officielles"}`,
    courant: `${d.theme.nom}, ${mois(d.genere_le)}`, pied: `${droit ? "Édition d’essai" : "Brouillon"}. ${x0.pied}`, 
   
    fiche: [["Thème étudié", d.theme.branche ? `${d.theme.nom} (${d.theme.branche})` : d.theme.nom], ["Secteur", x0.nom], ["Pays", `${pays} (${d.pays.pays_iso}, code ${d.pays.pays_code})`], ["Destinataires", x0.destinataires], ["Période des données", maj(periode)],
      [legal ? "Droit vérifié au" : "Contrôle effectué au", droit ? jour(droit.verifieLe) + (perime ? ", à revérifier" : "") : "À compléter"], ["Édition", statut]],
    bref, avant: [{ box: { title: "Comment lire ce rapport", text: [`Chaque sujet est lu trois fois : **la donnée** (ce que montrent les recherches), **le ${ref}** (${legal ? "le texte ou la décision applicable" : "ce que disent les sources officielles"}), puis **le commentaire** (ce que nous en déduisons).`,
      `Un volume de recherche mesure une curiosité ou un besoin d’information. Il ne mesure pas un nombre ${x0.unites}.`] } },
    ...(droit ? [] : [{ box: { title: "Ce brouillon est à compléter", text: [`Les chiffres sont remplis automatiquement. Les champs entre crochets et les consignes en vert sont à remplacer par ${x0.relecteur}.`] } }])],
    blocks: ranger(blocs) } };
}

module.exports = { numeroter, ranger, titre, QUESTIONS, construire, nomPays, mois, jour, pct, n };
