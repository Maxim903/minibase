// Onglet « Opportunités » : hypothèses, calculs et stratégie Google Ads. Aucune lecture de page ici : fichier testé par tests/test_opportunites.py.
"use strict";

/* Ce que chaque offre peut vendre, avec des hypothèses de départ -------------------------------------
   prix : HT, en euros · marge : % du prix qui reste après le coût de production · achats : commandes par acheteur, au total
   contact : clics qui laissent une demande ou commandent, en % · vente : demandes qui deviennent une vente, en % */
const OFFRES_VENTE = {
  professionnel: { nom: "Rendez-vous avec un professionnel", type: "Service", achat: "une demande de rendez-vous", hyp: { prix: 900, marge: 50, achats: 1.2, contact: 5, vente: 20 },
    cherche: "L'internaute a déjà compris qu'il lui faut quelqu'un. C'est la demande la plus proche de l'achat, et souvent la plus disputée.",
    vendre: "Un premier rendez-vous à prix fixe, puis un forfait pour suivre le dossier.", frein: "La peur d'un coût imprévisible. Affichez le prix du premier rendez-vous et le délai de réponse." },
  document: { nom: "Modèles et documents prêts à remplir", type: "Produit numérique", achat: "un achat en ligne", hyp: { prix: 29, marge: 90, achats: 1.1, contact: 3, vente: 100 },
    cherche: "L'internaute sait quel papier il doit produire et veut le finir aujourd'hui.",
    vendre: "Un pack de modèles avec sa notice, plutôt qu'un document seul : le prix d'un seul modèle couvre rarement les clics.", frein: "Beaucoup de modèles gratuits existent. La notice, la mise à jour et l'exemple rempli font la différence." },
  simulateur: { nom: "Simulateur ou calculateur en ligne", type: "Outil en ligne", achat: "un achat en ligne", hyp: { prix: 19, marge: 90, achats: 1.5, contact: 2.5, vente: 100 },
    cherche: "L'internaute veut un montant ou une date, tout de suite.",
    vendre: "Le calcul de base gratuit, puis un rapport détaillé payant, ou un rendez-vous pour vérifier le résultat.", frein: "Les simulateurs publics sont gratuits. Il faut apporter plus : explication, justificatifs, cas particuliers." },
  formation: { nom: "Formation", type: "Service", achat: "une demande d'inscription", hyp: { prix: 900, marge: 50, achats: 1.2, contact: 4, vente: 12 },
    cherche: "L'internaute, ou son employeur, veut acquérir une compétence ou remplir une obligation.",
    vendre: "Une session courte avec un programme, une date et un prix visibles.", frein: "Le financement. Dites clairement qui peut payer et sous quelles conditions." },
  logiciel: { nom: "Logiciel ou application", type: "Abonnement", achat: "un abonnement", hyp: { prix: 35, marge: 75, achats: 14, contact: 2, vente: 100 },
    cherche: "L'internaute veut faire la tâche régulièrement, sans repartir de zéro.",
    vendre: "Un abonnement mensuel avec un essai. Ici, « achats » est le nombre de mois payés.", frein: "La reprise des données existantes et la peur de l'engagement." },
  demarche: { nom: "Accompagnement pas à pas", type: "Service en ligne", achat: "un achat en ligne", hyp: { prix: 89, marge: 75, achats: 1.1, contact: 2.5, vente: 100 },
    cherche: "L'internaute connaît son but, pas les étapes. Il craint l'erreur ou le délai dépassé.",
    vendre: "Un parcours guidé : liste des pièces, dates limites, relecture du dossier avant envoi.", frein: "Il pense pouvoir faire seul. Montrez l'erreur fréquente que le parcours évite." },
  prestation: { nom: "Prestation à prix affiché", type: "Service", achat: "une demande de devis", hyp: { prix: 1200, marge: 50, achats: 1.1, contact: 5, vente: 18 },
    cherche: "L'internaute demande un prix ou un devis : il compare des offres.",
    vendre: "Une offre simple à comparer : contenu, durée et prix sur la même page.", frein: "La comparaison. Une preuve vérifiable et un prix lisible comptent plus qu'une promesse." },
  large: { nom: "Recherche large, déjà disputée", type: "Service", achat: "une demande de devis", hyp: { prix: 1200, marge: 50, achats: 1.1, contact: 2, vente: 15 },
    cherche: "L'internaute tape le sujet sans dire ce qu'il veut. Des annonceurs paient déjà pour ces mots, signe qu'une partie des recherches mène à un achat.",
    vendre: "Une page qui présente deux ou trois offres claires et laisse choisir.", frein: "Beaucoup de lecteurs cherchent seulement à comprendre. C'est l'hypothèse de conversion la plus fragile : testez petit." },
};

const HYP_COMMUNES = { change: 0.9, part: 40, ctr: 6 };
const CHAMPS_HYP = [
  ["prix", "Prix de vente (€ HT)", 1, 100000, 1], ["marge", "Marge avant publicité (%)", 1, 100, 1], ["achats", "Achats par acheteur, au total", 1, 200, 0.1],
  ["contact", "Conversion : clics qui demandent ou achètent (%)", 0.1, 60, 0.1], ["vente", "Demandes qui deviennent une vente (%)", 1, 100, 1],
  ["part", "Part des affichages obtenue (%)", 1, 100, 1], ["ctr", "Affichages qui donnent un clic (%)", 0.1, 60, 0.1], ["change", "Valeur de 1 $ en euros", 0.1, 5, 0.01],
];

/** Prudent, central, ambitieux : on bouge la conversion et le prix du clic, les deux inconnues d'un lancement. */
const SCENARIOS = [["Prudent", 0.6, 1.3], ["Central", 1, 1], ["Ambitieux", 1.4, 0.85]];

/**
 * Coût d'acquisition (CAC) = prix du clic ÷ part des clics qui finissent en vente.
 * Valeur d'un acheteur (LTV) = prix × marge × nombre d'achats. Calculée après les coûts, avant la publicité.
 */
function calculer(o, h, conv = 1, clic = 1) {
  const cpc = o.cpc * h.change * clic, contact = Math.min(1, (h.contact / 100) * conv), taux = contact * (h.vente / 100);
  const clics = o.volume * (h.part / 100) * (h.ctr / 100), ltv = h.prix * (h.marge / 100) * h.achats, cac = cpc / taux;
  const ventes = clics * taux, budget = clics * cpc;
  return { cpc, taux, contact, clics, budget, contacts: clics * contact, ventes, ltv, cac, ratio: ltv / cac, coutContact: cpc / contact,
    premier: h.prix * (h.marge / 100), resultat: ventes * ltv - budget, roas: (ventes * h.prix * h.achats) / budget,
    clicMax: ltv * taux, clicCible: (ltv * taux) / 3 };
}
const verdict = (ratio, ventes = 1) => (ratio >= 3 ? (ventes >= 1 ? ["success", "À tester en premier"] : ["running", "Rentable mais trop rare"]) : ratio >= 1 ? ["running", "À tester avec prudence"] : ["failure", "Perd de l'argent"]);

/** Clics à payer avant de conclure : si l'hypothèse était juste, il n'y aurait que 5 % de chances de n'avoir aucune conversion (règle de trois). */
const clicsDeTest = (h) => Math.ceil(300 / h.contact);

/** Stratégie d'enchères selon le nombre de conversions attendues (Google : au moins 30 en 30 jours pour juger un CPA cible). */
function encheres(r) {
  if (r.contacts >= 30) return ["Maximiser les conversions, puis CPA cible", `Environ ${Math.round(r.contacts)} conversions par mois attendues : assez pour viser un coût par conversion après le premier mois.`];
  return ["Maximiser les clics, avec un prix de clic maximal", `Environ ${r.contacts < 10 ? r.contacts.toFixed(1).replace(".", ",") : Math.round(r.contacts)} conversions par mois attendues, moins de 30 : les enchères automatiques manqueraient de données. Regroupez plusieurs opportunités dans la même campagne avant de passer au CPA cible.`];
}

const court = (t, max) => (t.length <= max ? t : null);
/** Titres (30 caractères) et descriptions (90 caractères) d'une annonce : seuls ceux qui tiennent sont proposés. */
function annonces(o) {
  const t = o.theme.replace(/\s*\([^)]*\)/g, "").trim(), p = {
    professionnel: ["Parlez à un professionnel", "Premier rendez-vous à prix fixe", "Rendez-vous à prix fixe", "Réponse sous 48 heures"], document: ["Modèles prêts à remplir", "Avec notice et exemple", "Téléchargement immédiat"],
    simulateur: ["Calculez en 3 minutes", "Résultat détaillé en ligne", "Rapport à conserver"], formation: ["Programme, dates et prix", "Formation courte", "Inscription en ligne"],
    logiciel: ["Essai sans engagement", "Prêt en quelques minutes", "Prix affiché"], demarche: ["Les étapes, une par une", "Pièces et délais vérifiés", "Dossier relu avant envoi"],
    prestation: ["Prix affiché", "Devis clair et rapide", "Comparez avant de choisir"], large: ["Trouvez l'offre adaptée", "Prix affiché", "Devis clair et rapide"] }[o.offre];
  const mot = o.mots[0]?.keyword || t;
  const titres = [t, mot[0].toUpperCase() + mot.slice(1), `${t} : les étapes`, `${t} : prix affiché`, ...p].map((x) => court(x, 30)).filter(Boolean);
  const descriptions = [`${t} : une offre claire, un prix affiché, une réponse rapide.`, "Voyez le contenu et le prix avant de vous décider. Aucun engagement.", OFFRES_VENTE[o.offre].type === "Service" ? "Expliquez votre situation en quelques lignes. Un professionnel vous répond." : "Accès immédiat après paiement. Mise à jour et aide incluses."].map((x) => court(x, 90)).filter(Boolean);
  return { titres: [...new Set(titres.map((x) => x.trim()))], descriptions };
}

const EUR = (n, d = n < 10 ? 2 : 0) => `${new Intl.NumberFormat("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d }).format(n)} €`;

/** Réglages Google Ads, un par ligne : [réglage, choix, pourquoi, état]. États : oui, plus tard, non. */
function reglages(o, h, pays) {
  const r = calculer(o, h), [strategie, raison] = encheres(r), jour = r.budget / 30.4, local = ["professionnel", "prestation", "large", "formation"].includes(o.offre);
  const devis = OFFRES_VENTE[o.offre].hyp.vente < 100, titres = annonces(o);
  return [
    ["Campagne", [
      ["Objectif", devis ? "Prospects" : "Ventes", `La conversion comptée est ${OFFRES_VENTE[o.offre].achat}.`, "oui"],
      ["Type de campagne", "Réseau de Recherche", "Vos données décrivent des recherches tapées. C'est le seul type qui répond directement à ces mots.", "oui"],
      ["Partenaires du Réseau de Recherche", "Désactivés au départ", "Le trafic y est moins lisible. À ouvrir quand le coût d'acquisition est connu.", "plus tard"],
      ["Réseau Display dans la campagne", "Désactivé", "Des affichages sans recherche fausseraient le test.", "non"],
      ["Performance Max", "Après 30 conversions par mois", "Ce type choisit seul les emplacements. Il lui faut d'abord des conversions fiables.", "plus tard"],
      ["Demand Gen, YouTube et Display", "Seulement pour faire connaître l'offre", "Ils créent la demande, ils n'y répondent pas. Budget séparé.", "plus tard"],
      ["Shopping", "Non", "Réservé aux produits physiques d'un catalogue Merchant Center.", "non"],
      ["Structure", "Une campagne par offre, un groupe d'annonces par thème", `Ici : groupe « ${o.theme} » dans la campagne « ${OFFRES_VENTE[o.offre].nom} ».`, "oui"],
      ["Dates de début et de fin", "90 jours, avec un point tous les 30 jours", "Une fin prévue évite de payer une campagne oubliée.", "oui"],
    ]],
    ["Budget et enchères", [
      ["Budget quotidien", EUR(jour), `Soit ${EUR(r.budget)} par mois pour obtenir ${h.part} % des affichages. Google peut dépenser jusqu'au double un jour donné, sans dépasser 30,4 fois ce budget sur le mois.`, "oui"],
      ["Stratégie d'enchères", strategie, raison, "oui"],
      ["Prix de clic maximal", EUR(Math.min(r.clicMax, Math.max(r.clicCible, r.cpc))), r.clicMax < r.cpc ? `Le clic coûte en moyenne ${EUR(r.cpc)}, plus que ce plafond de rentabilité. Avec ces hypothèses, vous aurez peu d'affichages.` : `Au-dessus de ${EUR(r.clicMax)}, chaque vente perd de l'argent.`, "oui"],
      ["CPA cible", EUR(r.ltv / 3 * (h.vente / 100)), `Coût maximal d'une conversion pour garder une valeur d'acheteur égale à trois fois le coût d'acquisition.`, "plus tard"],
      ["ROAS cible", `${Math.round(300 / (h.marge / 100))} %`, "Chiffre d'affaires ÷ publicité, pour le même objectif de trois pour un. Utile seulement si les ventes ont des montants différents.", "plus tard"],
      ["Portefeuille d'enchères et budget partagé", "Quand plusieurs campagnes tournent", "Ils additionnent les conversions pour aider les enchères automatiques.", "plus tard"],
      ["Ajustements saisonniers", "Seulement pour une action de quelques jours", "La saison normale est déjà prise en compte par les enchères automatiques.", "plus tard"],
    ]],
    ["Ciblage", [
      ["Zone géographique", local ? `Votre zone de travail, pas tout le pays (${pays})` : pays, local ? "L'onglet Données, vue Territoires, montre les départements où l'on cherche le plus." : "Un service en ligne se vend partout où la même règle s'applique.", "oui"],
      ["Option de zone", "Présence", "Le réglage de départ de Google ajoute les personnes seulement « intéressées » par la zone.", "oui"],
      ["Langue", "Français, et la langue du navigateur si votre offre existe dans cette langue", "Les annonces et la page doivent être dans la langue choisie.", "oui"],
      ["Appareils", "Tous, sans ajustement", "Comparez ordinateur et téléphone après 100 clics sur chacun.", "oui"],
      ["Calendrier", devis ? "Heures où quelqu'un peut répondre, puis élargir" : "Toute la semaine", devis ? "Une demande rappelée vite se transforme mieux." : "L'achat se fait sans vous.", "oui"],
      ["Âge, sexe, revenus", "Observer, ne rien exclure", "Les volumes sont trop faibles pour conclure au départ.", "oui"],
      ["Segments d'audience", "En observation", "Vous voyez leurs résultats sans réduire la diffusion.", "oui"],
      ["Remarketing et listes de contacts", "À vérifier avec le règlement avant tout usage", "Google limite ces listes sur les sujets sensibles, par exemple le divorce, une infraction ou des difficultés financières.", "plus tard"],
      ["Exclusions d'adresses IP", "Votre équipe", "Vos propres clics fausseraient les chiffres.", "oui"],
    ]],
    ["Mots-clés", [
      ["Expression exacte", `Les ${Math.min(10, o.mots.length)} premiers mots-clés du tableau`, "On paie d'abord pour les recherches mesurées dans vos données.", "oui"],
      ["Expression (requête proche)", "Les suivants", "Elle capte les formulations que vos collectes n'ont pas vues.", "oui"],
      ["Requête large", "Seulement avec des enchères sur les conversions", "Sans données de conversion, elle attire des recherches éloignées.", "plus tard"],
      ["AI Max", "Plus tard, en expérience", "Il élargit les recherches et réécrit les annonces. Il a besoin d'enchères fondées sur les conversions. Sur un sujet juridique, relisez chaque texte.", "plus tard"],
      ["Mots-clés à exclure", "La liste en bas de cet onglet", "Gratuit, définition, emploi, sites publics : ces clics n'achètent pas.", "oui"],
      ["Rapport sur les termes de recherche", "À lire chaque semaine", "C'est la source des nouveaux mots à ajouter ou à exclure.", "oui"],
      ["Insertion dynamique de mots-clés", "Non", "Le texte inséré peut devenir faux ou maladroit sur un sujet juridique ou de santé.", "non"],
    ]],
    ["Annonces et page", [
      ["Annonce responsive", "Jusqu'à 15 titres et 4 descriptions", `Titres de départ : ${titres.titres.slice(0, 5).join(" · ")}`, "oui"],
      ["Titres épinglés", "Un seul, le thème en position 1", "Trop de titres épinglés empêchent Google de trouver la meilleure combinaison.", "oui"],
      ["Liens annexes, accroches, extraits", "Prix, déroulement, délais, questions fréquentes", "Ils agrandissent l'annonce sans coûter plus par affichage.", "oui"],
      ["Prix et promotion", "Prix oui, promotion non", "Le prix écarte les clics qui n'achèteront pas.", "oui"],
      ["Appel, lieu, formulaire", local ? "Oui" : "Non", local ? "Utile quand la vente passe par un échange." : "La vente se fait sur la page.", local ? "oui" : "non"],
      ["Image, logo, nom de l'entreprise", "Oui, avec vos propres visuels", "Ils rendent l'annonce reconnaissable.", "oui"],
      ["Page d'arrivée", "Une page par groupe d'annonces", "Même mots que la recherche, prix visible, une seule action possible.", "oui"],
      ["Niveau de qualité", "Viser 7 sur 10 ou plus", "Il combine le taux de clics attendu, la pertinence de l'annonce et la page. Un bon niveau réduit le prix du clic.", "oui"],
      ["Rotation des annonces", "Optimiser", "Google montre plus souvent l'annonce qui marche.", "oui"],
    ]],
    ["Mesure", [
      ["Conversion principale", OFFRES_VENTE[o.offre].achat[0].toUpperCase() + OFFRES_VENTE[o.offre].achat.slice(1), "Une seule conversion principale. Les autres (page vue, document ouvert) restent secondaires.", "oui"],
      ["Valeur de conversion", EUR(r.ltv * (h.vente / 100)), "Valeur d'un acheteur × chance de vendre. Elle permet de comparer les campagnes entre elles.", "oui"],
      ["Consentement (mode Consent)", "Obligatoire avant la première annonce", "Pour les internautes européens, Google demande un accord transmis avec les mesures. Vérifiez aussi vos obligations RGPD.", "oui"],
      ["Suivi avancé des conversions", "Après accord des personnes et vérification RGPD", "Il améliore la mesure avec des données chiffrées, comme l'adresse e-mail.", "plus tard"],
      ["Ventes conclues hors ligne", devis ? "À importer chaque semaine" : "Sans objet", devis ? "Sans elles, Google optimise les demandes, pas les ventes." : "La vente est déjà mesurée en ligne.", devis ? "oui" : "non"],
      ["Attribution", "Basée sur les données", "Elle répartit la vente entre les clics qui y ont mené.", "oui"],
      ["Marquage automatique et balises UTM", "Activés", "Pour retrouver chaque clic dans vos statistiques.", "oui"],
    ]],
    ["Pilotage", [
      ["Application automatique des recommandations", "Désactivée", "Google peut sinon ajouter des mots-clés ou augmenter le budget sans vous.", "non"],
      ["Expériences", "Une à la fois : la page, puis le prix, puis les enchères", "Changer deux choses ensemble empêche de savoir laquelle a compté.", "plus tard"],
      ["Part d'impressions perdue", "À lire chaque semaine", "Perdue à cause du budget : augmentez-le. Perdue à cause du classement : améliorez l'annonce et la page.", "oui"],
      ["Règles et scripts", "Alerte si la dépense dépasse le test sans conversion", `Ici, après ${clicsDeTest(h)} clics.`, "plus tard"],
    ]],
  ];
}

/** Hypothèses vérifiables : ce qu'on croit, comment le tester, à partir de quand on renonce. */
function hypotheses(o, h) {
  const r = calculer(o, h), test = clicsDeTest(h), offre = OFFRES_VENTE[o.offre];
  return [
    ["Demande", `Les internautes tapent ces recherches environ ${Math.round(o.volume).toLocaleString("fr-FR")} fois par mois, et ce besoin mène à un achat.`, "Lire les termes de recherche après 100 clics.", "Moins de la moitié des termes correspondent à l'offre."],
    ["Conversion", `${String(h.contact).replace(".", ",")} % des clics donnent ${offre.achat}.`, `Payer ${test} clics, soit environ ${EUR(test * r.cpc)}.`, `Aucune conversion après ${test} clics : le vrai taux est très probablement plus bas.`],
    ...(h.vente < 100 ? [["Transformation", `${h.vente} % des demandes deviennent une vente.`, "Suivre les 30 premières demandes jusqu'à la signature.", `Moins de ${Math.max(1, Math.round(30 * h.vente / 200))} ventes sur 30 demandes.`]] : []),
    ["Prix", `Un acheteur accepte ${EUR(h.prix)} HT.`, `Comparer deux pages : ${EUR(h.prix)} et ${EUR(h.prix * 1.3)}.`, "Le prix haut rapporte moins de marge par clic que le prix de départ."],
    ["Acquisition", `Une vente coûte au plus ${EUR(r.cac)} de publicité.`, "Diviser la dépense par les ventes, chaque mois.", `Le coût reste au-dessus de ${EUR(r.ltv)}, la valeur d'un acheteur.`],
    ...(h.achats > 1 ? [["Fidélité", `Un acheteur commande ${String(h.achats).replace(".", ",")} fois en moyenne.`, "Compter les commandes par acheteur, six mois après la première.", `Moins de ${String((1 + (h.achats - 1) / 2).toFixed(2)).replace(".", ",")} commande par acheteur en moyenne.`]] : []),
  ];
}

if (typeof module !== "undefined") module.exports = { OFFRES_VENTE, HYP_COMMUNES, CHAMPS_HYP, SCENARIOS, calculer, verdict, clicsDeTest, encheres, annonces, reglages, hypotheses };
