// Onglet « Radar » : quels marchés ont déjà une demande et des annonceurs qui paient ?
// Part des chiffres (prix du clic, concurrence, recherches), jamais d'un mot choisi au hasard. Lecture seule, sans dépense.
import { plat, sansVariantes } from "./opportunites.js";

const rx = (mots) => new RegExp(`(^|[^a-z0-9])(${mots})(?=$|[^a-z0-9])`);

/** Signes d'une demande installée : seuils appliqués à toutes les collectes. */
export const SEUILS = { cpc: 3, concurrence: 40, volume: 200 };

/** Recherches écartées : on ne prend pas la place d'une marque, et la gratuité ne s'achète pas. */
export const ECARTES = [
  ["marque", "Une marque, un site ou un avis sur un produit", "avis|mon compte|connexion|login|telephone|edf|engie|totalenergies|revolut|indy|qonto|shine|axa|allianz|april|gmf|groupama|macif|maif|maaf|mma|matmut|generali|swisslife|direct assurance|credit agricole|credit mutuel|caisse d.epargne|banque postale|bnp|boursorama|boursobank|meilleurtaux|lesfurets|lelynx|leocare|qivio|notilus|agirc arrco|france travail|pole emploi|apec|caf|urssaf|ameli|cpam|impots?|la poste|litier francais|abritel|sumup|paddle|assurea|carglass|ohm energie|verisure|led?gar|ledger|hubspot|comme j.aime|n26|mailchimp|mailjet|norton|livi|aircall|rentalcars|moquet|enedis|infogreffe|docu?s?sign|burj \\w+|runway|gocompare|we ?buy ?any\\w*|shopify|bupa|rac|sage|quick ?b\\w*|aviva|admiral|copilot|trade 212|medexpress|bolt pharmacy|stepchange|semrush|semup|emma|lloyds?|celebrity|celebrities|login|log in|contact number|customer service|amazon|leboncoin|leroy merlin|ikea|google|canva|linkedin"],
  ["gratuit", "Demande de gratuité ou d'aide publique", "gratuit\\w*|free|sans payer|aides? de l.etat|remuneree?s?"],
  ["definition", "Définition, scolaire ou recherche d'emploi", "definition|def|signification|synonyme|traduction|c.est quoi|qu.est.ce|recrutement|offres? d.?emploi|fiche metier|salaire|stage|alternance|master|licence|bts|but|meaning|jobs?|salary|vacanc(y|ies)|apprenticeships?|alterne|bonne alternance"],
].map(([id, nom, mots]) => ({ id, nom, test: rx(mots) }));

/**
 * Marchés reconnus, du plus précis au plus large : une recherche va dans le premier qui la reconnaît.
 * acces : libre (rien d'obligatoire pour vendre un conseil ou un outil), verifier (condition ou agrément selon l'offre),
 * reglemente (réservé à des professions ou entreprises autorisées).
 */
export const MARCHES = [
  ["medicament", "Médicaments sur ordonnance", "reglemente", "(mounjaro|monjaro|majaro|wegovy|ozempic|glp|doxy\\w*|minoxidil|finasteride|viagra|sildenafil|weight loss (inj\\w*|drugs?|pills?|jabs?)|pharmac(y|ie))",
    "Une personne qui veut un traitement.", "Rien : la vente et la publicité sont réservées aux pharmacies autorisées.", "Vente et publicité strictement encadrées."],
  ["jeux", "Jeux d'argent et paris", "reglemente", "paris? sportifs?|pari sport|poker|casinos?|betting|bets?|bingo|slots?|loto",
    "Un joueur.", "Rien : l'activité exige une licence.", "Licence obligatoire."],
  ["cse", "Obligations des employeurs", "verifier", "(election|formation|externalis\\w*|budget|mise en place).*\\b(cse|ssct|elus)|cse externalise|ssct|document unique|duerp?|qvt|qvct|qualite de vie au travail|bilan social|reglement interieur|entretiens? (de parcours )?professionnels?|risques professionnels|affichage obligatoire|index egalite|hr compliance|employment law|staff handbook|risk assessments?|health and safety|dbs checks?",
    "Un employeur ou son service RH, poussé par une obligation et une date.", "Un accompagnement clé en main : dossier préparé, calendrier, modèles remplis, rappel des échéances.",
    "La formation des élus du CSE exige un organisme agréé ou habilité. Le conseil juridique payant est réservé aux professions autorisées."],
  ["assurance", "Assurance et mutuelle", "reglemente", "assurances?|mutuelles?|assurance\\w*|mutuelle\\w*|prevoyance|complementaire sante|responsabilite civile|multirisque|decennale|obseques?|rc pro|loi lemoine|assur\\w*|mutuels?|insurances?|insure[ds]?|insurers?|life cover|funeral plans?",
    "Un particulier ou une entreprise qui doit s'assurer.", "La mise en relation avec un courtier immatriculé, jamais le contrat vous-même.",
    "Vendre ou conseiller une assurance demande une immatriculation à l'Orias."],
  ["credit", "Crédit, banque et placement", "reglemente", "credits?|prets?|comptes? (pro|bancaire)|ouvrir (un )?comptes?|banques?|transfert d?.?argent|(achat|acheter).*actions?|placements?|bourse|trading|scpi|defiscalisation|loans?|mortgages?|remortgag\\w*|credit cards?|bad credit|overdraft|current accounts?|business accounts?|isas?|invest\\w*|pensions?|financ\\w*|debts?|cartes? de credit|pea|assurance vie|comptes? (bancaires?|en ligne)|rachats?",
    "Un particulier ou une entreprise qui cherche un financement ou un compte.", "La mise en relation avec un intermédiaire autorisé.",
    "Le crédit, les comptes et les placements sont réservés à des entreprises autorisées ou immatriculées."],
  ["avocat", "Avocat et conseil juridique", "reglemente", "avocate?s?|notaires?|huissiers?|conseil juridique|solicitors?|lawyers?|barristers?|legal advice|conveyanc\\w*",
    "Un internaute avec un litige ou une démarche à enjeu.", "Des outils ou des études pour les cabinets, plutôt que le conseil lui-même.",
    "La consultation juridique payante est réservée aux professions autorisées."],
  ["officiel", "Documents officiels et points de permis", "reglemente", "kbis|(recuperation|stage).*points?|carte grise|casier|acte de naissance|passeport|visa|passports?|visas?|driving licen[cs]e|birth certificates?|speed awareness|ants",
    "Un internaute pressé d'obtenir un document ou une formalité.", "Rien de simple : le service public le fait déjà, souvent sans frais.",
    "Google limite fortement la publicité pour les documents officiels. Les stages de points exigent un agrément de la préfecture."],
  ["bilan", "Bilan de compétences", "verifier", "bilans? de competences?|evolution professionnel|reconversion|coaching|career (change|coach\\w*|advice)",
    "Un salarié qui veut changer de poste ou de métier.", "Un parcours à distance, ou des outils pour les organismes déjà certifiés.",
    "Le paiement par le CPF exige un organisme certifié Qualiopi."],
  ["formation", "Formation professionnelle", "verifier", "formations?|formateurs?|cap petite enfance|secretaires?.*medic\\w*|habilitation electrique|(permis|anglais|sejour).*cpf|cpf|cned|cap .*(candidat|cned)|apprendre|cours|certifications?|courses?|trainings?|qualifications?|diplomas?|nvq|qualiopi|lessons?",
    "Un salarié, un demandeur d'emploi ou une entreprise.", "Une formation courte sur un geste précis, en ligne, puis un accompagnement.",
    "Déclaration d'activité obligatoire. Le financement CPF ou public exige la certification Qualiopi."],
  ["gestion", "Gestion et outils d'entreprise", "libre", "factur\\w*|notes? de frais|logiciels?|fiches? de paie|gestion|(planning|suivi|timelapse)|erp|crm|tableau de bord|signature electronique|archivage|crm|invoic\\w*|payroll|accounting|bookkeeping|software|expenses?|signature numerique|noms? de domaine|domain names?|tpe|terminal de paiement|card (machine|reader)s?",
    "Un dirigeant ou un comptable qui perd du temps, ou qui doit se mettre en règle.", "Le choix et l'installation d'un outil existant, avec réglages et prise en main. Créer un logiciel serait long.",
    "Une plateforme de facturation électronique doit être agréée. Aider à choisir et installer reste libre."],
  ["creation", "Création et vie de l'entreprise", "verifier", "(creation|creer|ouvrir).*(entreprise|societe|sasu|sarl|eurl|sas|sci|micro)|domiciliation|cession de parts|statuts?|business plan|previsionnel|auto.?entrepreneurs?|expert.?comptable|(company|business) (formation|registration)|register a (company|business)|accountants?|business plans?|micro.?societes?|virtual office|registered office",
    "Un créateur ou un dirigeant qui a une étape à franchir.", "Un dossier de lancement : prévisionnel, démarches expliquées, liste de contrôle.",
    "La domiciliation exige un agrément. La rédaction de statuts pour autrui est réservée aux professions autorisées."],
  ["etudes", "Études, marketing et site internet", "libre", "etudes? de marche|(referencement|seo|sea|netlinking)|(creation|refonte|creer).*site|(agence|strategie).*(web|marketing|digitale|communication)|e.?commerce|vendre (sur|en) |publicite|prospection|emailing|logo|market research|web ?design\\w*|websites?|digital marketing|google ads|drop ?ship\\w*",
    "Un dirigeant ou un porteur de projet qui doit décider ou se faire connaître.", "Une étude de demande sur son activité et sa zone : la console produit déjà la matière.",
    null],
  ["evenement", "Événements et objets d'entreprise", "libre", "seminaires?|team.?building|evenementiel|goodies|tampons?|cachets? .*entreprise|cadeaux? .*(entreprise|affaires)|flyers?|cartes? de visite|personnalises?|traiteurs?|albums? photos?|livres? photos?|photo books?|(imprim\\w*|print\\w*) ?(photos?|en ligne|online|shop)?|faire.?parts?|kakemonos?|ecocups?|business cards?|banners?|leaflets?|stickers?|etiquettes?|goodies?|wedding (invitations?|invites?)|corporate (gifts?|events?)|catering",
    "Une entreprise qui commande avec un budget et une date.", "La recherche et la commande pour l'entreprise, avec un fournisseur déjà équipé.",
    "Un séjour avec transport et hébergement demande une immatriculation d'agence de voyages."],
  ["energie", "Énergie et contrats de la maison", "verifier", "contrats? (elec|electri|gaz|energie)\\w*|electricite|panneaux? (solaires?|photovoltaiques?)|pompe a chaleur|fournisseur|box internet|isolation|contrat elec|renov|cee|anah|solar( panels?)?|panneaux? solar\\w*|panneaux? photovolta\\w*|heat pumps?|boilers?|energy (supplier|deals?|tariffs?)|electricity|insulation|iso exterieur|compare\\w* electricite",
    "Un foyer qui emménage ou veut payer moins.", "La comparaison et la mise en relation avec un fournisseur, payée à la commission.",
    "Le démarchage est encadré, et les travaux aidés exigent des entreprises labellisées."],
  ["travaux", "Travaux, dépannage et nettoyage", "verifier", "(couverture|couvreur|toiture|plomb\\w*|electricien|serrur\\w*|chauffag\\w*|renovation|travaux|macon\\w*|peintre|demenag\\w*|nettoyage|debarras|menuis\\w*|debouch\\w*|chantier)|(punaises?|cafards?|rats?|souris|guepes|frelons|nuisibles?|deratisation)|pose de|(plumb\\w*|locksmiths?|roof\\w*|electricians?|builders?|removals?|pest control|cleaners?|cleaning|skip hire|drain\\w*|handyman|man and van|extensions?)|clim|climatisation|fenetres?|volets?|double glazing|extension maison|bondeur|dems",
    "Un foyer ou une entreprise avec un problème urgent.", "La mise en relation avec des artisans locaux déjà en règle, payée au contact.",
    "Selon le métier : qualification, assurance décennale ou certificat pour les produits antinuisibles."],
  ["immobilier", "Immobilier", "verifier", "immobili\\w*|(estimation|vendre|louer|location|achat).*(maison|appartement|bien|logement|bureaux?|local)|diagnostics?|syndic|gestion locative|estate agents?|letting agents?|property (valuation|management)|house valuation|office space|rent a? ?(room|flat|office)|diag.?immo",
    "Un propriétaire, un vendeur ou un locataire.", "Un dossier prêt à l'emploi ou une estimation documentée.",
    "La transaction et la gestion pour autrui exigent une carte professionnelle."],
  ["personne", "Aide à domicile et services à la personne", "verifier", "(aide|menage|femme de|garde).*(menagere?|domicile|enfants?|menage)|baby.?sitting|teleassistance|soutien scolaire|femme.?de menage|auxiliaire.?de vie|nurser(y|ies)|childcare|nann(y|ies)|care homes?|home care|tutors?",
    "Une famille qui a besoin d'aide régulièrement.", "La mise en relation avec des intervenants déclarés.",
    "Déclaration, et agrément pour les publics fragiles."],
  ["sante", "Santé, bien-être et beauté", "verifier", "(dentaire|dentiste|implant|lunettes|lentilles|audition|auditi\\w*|epilation|massage|minceur|maigrir|medecin|psycholog\\w*|hypnose|naturopathe|cure|greffe|botox)|dental|dentists?|invisalign|braces|hearing aids?|audioprothes\\w*|laser|physio\\w*|private (gp|doctor)|teleconsult\\w*|hair transplant|glasses|contact lenses|veneers|epilateurs?",
    "Une personne qui veut être soignée ou se sentir mieux.", "Des services de prise de rendez-vous ou d'information pour les praticiens.",
    "Les soins sont réservés aux professions de santé, et la publicité est encadrée."],
  ["voyage", "Voyages et transports", "verifier", "(cruises?|croisieres?|holidays?|vacances|hotels?|flights?|vols?|voyages?|location ski|airport parking|(parking|air) .*(airport|parking)|airport|locations? de vacances|car (rental|hire))",
    "Un voyageur qui réserve à une date précise.", "L'organisation d'un déplacement précis, payée à la commission.", "La vente de séjours exige une immatriculation d'agence de voyages."],
  ["auto", "Automobile et mobilité", "verifier", "(voitures?|auto|vehicules?|utilitaires?|leasing|loa|lld|garage|pneus?|pare.?brise|permis|vtc|taxi|camion)|cars?|vans?|vehicles?|mot|tyres?|breakdown( cover)?|scrap my car|telepeage|motos?|par.?bris\\w*",
    "Un conducteur ou une entreprise avec des véhicules.", "La comparaison et la mise en relation avec des professionnels équipés.",
    "Conditions selon le métier : agrément, capacité ou assurance."],
  ["langues", "Traduction et langues", "libre", "traduct\\w*|interprete|translat\\w*|interpreters?",
    "Un particulier ou une entreprise avec un document à remettre.", "La gestion de la commande, faite par un traducteur partenaire.",
    "Une traduction officielle doit être signée par un traducteur agréé par une cour d'appel."],
  ["internet", "Internet, téléphone et sécurité informatique", "verifier", "(internet|intrnet|fibre|wifi|broadband|esim|sim( only)?|forfaits? mobiles?|vpns?|antivirus|antiv|hebergement web|web hosting)",
    "Un foyer ou une petite entreprise qui change de fournisseur.", "La comparaison et l'installation, payées à la commission ou au forfait.", "Pour comparer des offres : information claire sur les commissions reçues."],
  ["cv", "CV et candidatures", "libre", "cvs?|resumes?|lettres? de motivation|cover letters?|interview (tips|coach\\w*)",
    "Un candidat pressé de postuler.", "Un CV refait en 48 heures, avec une lettre adaptée à l'offre visée.", null],
  ["maison", "Équipement de la maison", "libre", "matelas|mattress(es)?|beds?|lits?|blinds?|canapes?|sofas?|alarmes?( maison)?|burglar alarms?|pergolas?|kitchens?|cuisines?|radiat\\w*|flooring|parquet",
    "Un foyer qui compare avant un achat important.", "La vente en ligne avec un fournisseur, ou un guide de choix payé à la commission.", "Vente en ligne : droit de retour de 14 jours et garanties légales."],
  ["animaux", "Animaux", "verifier", "veterinaires?|vets?|croqu\\w*|chiens?|chats?|dogs?|cats?|pupp(y|ies)|pet",
    "Un propriétaire d'animal.", "Des produits ou services du quotidien, livrés ou à domicile.", "Les soins sont réservés aux vétérinaires. Garder des animaux demande une formation reconnue."],
  ["nutrition", "Sport et nutrition", "verifier", "whey|proteines?|protein( powder)?|complements? alimentaires?|supplements?|coach sportif|personal trainer|gym",
    "Une personne qui suit un objectif de forme.", "Un programme personnalisé ou une vente en ligne avec un fournisseur.", "Aucune promesse de santé. Encadrer du sport contre paiement exige un diplôme."],
].map(([id, nom, acces, mots, acheteur, vendre, condition]) => ({ id, nom, acces, test: rx(mots), acheteur, vendre, condition }));

const PETITS = new Set("comment pour avec sans dans chez entre plus moins prix tarif tarifs devis ligne pas cher meilleur meilleure faire acheter achat france paris lyon marseille best cheap near with your from london compare".split(" "));
const jetons = (q) => [...new Set(q.split(/[^a-z0-9]+/).filter((m) => m.length > 3 && !PETITS.has(m)).map((m) => m.replace(/s$/, "")))];

/** Marchés encore inconnus de la liste : regroupés par le mot qu'ils ont en commun, sans rien inventer sur les conditions de vente. */
function autour(lignes) {
  const restants = new Set(lignes), groupes = [];
  for (;;) {
    const compte = new Map();
    for (const r of restants) for (const m of jetons(plat(r.keyword))) compte.set(m, [...(compte.get(m) || []), r]);
    const [mot, l] = [...compte].sort((a, b) => b[1].length - a[1].length || somme(b[1], "volume") - somme(a[1], "volume") || a[0].localeCompare(b[0]))[0] || [];
    if (!mot || l.length < 3) break;
    groupes.push([{ id: `mot-${mot}`, nom: `Autour de « ${mot} »` }, l]);
    for (const r of l) restants.delete(r);
  }
  return [groupes, [...restants]];
}

const somme = (l, k) => l.reduce((a, r) => a + (r[k] || 0), 0);
const borne = (x) => Math.max(0, Math.min(1, x));
const ACHAT = rx("prix|tarifs?|couts?|devis|acheter|achat|commander|louer|souscrire|pas cher|en ligne|entreprise|externalis\\w*|agence|logiciels?|obligatoires?|immediate?|urgent|urgence|comparateur|comparez?|comparer|autour de moi|a proximite|prices?|costs?|quotes?|buy|cheap|deals?|compare|near ?.?me|hire|rental|online|emergency|software|for sale");

/** Marchés où une obligation, une date ou une urgence pousse à acheter, même si la recherche ne contient pas « prix » ou « devis ». */
const PRESSANTS = new Set(["cse", "gestion", "travaux", "officiel"]);

/** Cinq signes sur 20 points. Une donnée absente vaut 10 : ni bonus, ni pénalité. */
export function noter(m) {
  const plein = m.mois.length >= 12 ? m.mois.slice(-12).map((x) => x.volume) : null;
  const moyenne = plein && plein.reduce((a, b) => a + b, 0) / plein.length;
  const creux = plein && [...plein].sort((a, b) => a - b).slice(0, 3).reduce((a, b) => a + b, 0) / 3;
  const arrondi = (x) => Math.round(20 * borne(x));
  return {
    demande: arrondi((Math.log10(Math.max(1, m.volume)) - 2.3) / 2.7),       // 200 recherches : 0 ; 100 000 : 20
    prix: arrondi(Math.log(Math.max(1, m.cpc)) / Math.log(20)),              // 1 $ : 0 ; 20 $ et plus : 20
    achat: Math.max(arrondi(m.achat / 0.6), PRESSANTS.has(m.marche) ? 15 : 0), // 60 % des recherches disent l'achat : 20
    regularite: plein ? arrondi((creux / moyenne - 0.2) / 0.6) : 10,          // les mois creux tiennent la moyenne
    acces: { libre: 20, verifier: 10, reglemente: 0, inconnu: 10 }[m.acces],
  };
}

/** Parmi les variantes d'une recherche, celle qui emploie les mots les plus courants : « car insurance quote » plutôt que « insurance q ». */
function lisible(lignes) {
  const compte = new Map(), plus = (k) => compte.set(k, (compte.get(k) || 0) + 1);
  const morceaux = (k) => { const m = plat(k).split(/[^a-z0-9]+/).filter(Boolean); return [...m, ...m.slice(1).map((x, i) => `${m[i]} ${x}`)]; };
  for (const r of lignes) morceaux(r.keyword).forEach(plus);
  const score = (k) => { const m = morceaux(k); return m.reduce((s, x) => s + Math.log(compte.get(x)), 0) / m.length - (new Set(m).size < m.length ? 5 : 0) - m.length / 10; };
  return (formes) => (formes.length < 2 ? formes[0] : formes.map((k) => [score(k), k]).sort((a, b) => b[0] - a[0] || a[1].length - b[1].length || a[1].localeCompare(b[1]))[0][1]);
}

const FRANCE = 2250;
/** Les conditions décrites sont celles de la France : ailleurs, seul le risque d'activité réglementée est gardé. */
const adapter = (m, lieu) => (lieu === FRANCE || !m.condition && m.acces === "inconnu" ? m
  : { ...m, acces: m.acces === "reglemente" ? m.acces : "inconnu", condition: "Règles de ce pays à vérifier avant de vendre." });

/** Le tri se fait pays par pays : deux pays ne se mélangent jamais. */
export function radar(lignes) {
  const parPays = new Map();
  for (const l of lignes) parPays.set(l.location_code, [...(parPays.get(l.location_code) || []), l]);
  const pays = [...parPays].map(([location_code, l]) => ({ location_code, lues: l.length, ...unPays(l, location_code) })).sort((a, b) => b.lues - a.lues);
  return { pays, seuils: SEUILS };
}

function unPays(lignes, lieu) {
  const groupes = new Map(), inconnus = [], ecartes = new Map(ECARTES.map((e) => [e.id, { id: e.id, nom: e.nom, volume: 0, nb: 0, exemples: [] }]));
  const nommer = lisible(lignes), uniques = sansVariantes(lignes.map((l) => ({ secteur: "", ...l }))).sort((a, b) => b.volume - a.volume);
  for (const r of uniques) {
    const formes = r.formes.map(plat);
    r.keyword = nommer(r.formes);
    // Écartée si son nom le dit, ou un tiers de ses variantes : une seule faute de frappe proche d'une marque ne suffit pas.
    const e = ECARTES.find((x) => x.test.test(plat(r.keyword)) || formes.filter((q) => x.test.test(q)).length * 3 >= formes.length)?.id || (r.intent === "navigationnel" ? "marque" : null);
    if (e) {
      const x = ecartes.get(e);
      x.volume += r.volume; x.nb += 1;
      if (x.exemples.length < 8) x.exemples.push(r.keyword);
      continue;
    }
    const q = plat(r.keyword), m = MARCHES.find((x) => x.test.test(q)) || MARCHES.find((x) => formes.some((f) => x.test.test(f)));
    if (!m) { inconnus.push(r); continue; }
    if (!groupes.has(m.id)) groupes.set(m.id, [m, []]);
    groupes.get(m.id)[1].push(r);
  }
  const [autres, isolees] = autour(inconnus);
  for (const [m, rs] of autres) groupes.set(m.id, [{ acces: "inconnu", ...m }, rs]);
  const marches = [...groupes].map(([id, [brut, l]]) => {
    const m = adapter(brut, lieu);
    const volume = somme(l, "volume"), mois = new Map(), avecSerie = l.filter((r) => r.serie);
    for (const r of avecSerie) for (const p of r.serie.split(" ")) { const [ym, v] = p.split(":"); mois.set(ym, (mois.get(ym) || 0) + Number(v)); }
    const { test, ...fiche } = m;
    const x = { ...fiche, id: `${lieu}|${id}`, marche: m.id, location_code: lieu, volume, nb: l.length, cpc: l.reduce((a, r) => a + r.cpc * r.volume, 0) / volume,
      concurrence: Math.round(somme(l, "concurrence") / l.length), achat: somme(l.filter((r) => ACHAT.test(plat(r.keyword)) || r.intent === "transactionnel" || r.intent === "commercial"), "volume") / volume,
      // La courbe ne vaut que si elle couvre l'essentiel du marché.
      mois: somme(avecSerie, "volume") >= volume / 2 ? [...mois].sort().map(([ym, v]) => ({ ym, volume: v })) : [],
      nouveaux: l.filter((r) => r.source === "radar").length,
      mots: [...l].sort((a, b) => b.volume * b.cpc - a.volume * a.cpc).slice(0, 60).map(({ keyword, volume: v, cpc, concurrence, variantes }) => ({ keyword, volume: v, cpc, concurrence, variantes })) };
    x.points = noter(x);
    x.note = Object.values(x.points).reduce((a, b) => a + b, 0);
    return x;
  }).sort((a, b) => b.note - a.note || b.volume - a.volume);
  return { marches, ecartes: [...ecartes.values()], distinctes: uniques.length,
    isolees: { nb: isolees.length, volume: somme(isolees, "volume"), mots: isolees.slice(0, 40).map((r) => ({ keyword: r.keyword, volume: r.volume, cpc: r.cpc, concurrence: r.concurrence, variantes: r.variantes })) } };
}

/** Recherches des collectes qui passent les seuils ; avecRadar ajoute celles trouvées par l'action « radar ». */
export function sql(t, avecRadar) {
  const serie = (alias) => `ARRAY_TO_STRING(ARRAY(SELECT CONCAT(FORMAT_DATE('%Y-%m', m.month), ':', m.search_volume) FROM UNNEST(${alias}.monthly_searches) m
          WHERE m.search_volume IS NOT NULL ORDER BY m.month), ' ')`;
  return `WITH x AS (
      SELECT r.location_code, r.collected_at, k.keyword, k.keyword_norm, k.search_volume AS volume, k.cpc, k.ads_competition_index AS concurrence, k.intent,
        v.low_top_of_page_bid AS enchere_basse, v.high_top_of_page_bid AS enchere_haute, ${serie("v")} AS serie, 'collectes' AS source, 1 AS rang
      FROM ${t("keywords")} k JOIN ${t("runs")} r USING (run_id)
      LEFT JOIN ${t("ads_volumes")} v ON v.run_id = k.run_id AND v.keyword_norm = k.keyword_norm AND v.location_code = r.location_code
      UNION ALL
      SELECT r.location_code, r.collected_at, k.keyword, k.keyword_norm, k.search_volume, k.cpc, CAST(ROUND(100 * k.competition) AS INT64), k.intent,
        CAST(NULL AS FLOAT64), CAST(NULL AS FLOAT64), CAST(NULL AS STRING), 'collectes', 3
      FROM ${t("keywords", "keyword_360")} k JOIN ${t("runs", "keyword_360")} r USING (run_key)${avecRadar ? `
      UNION ALL
      SELECT location_code, collected_at, keyword, keyword_norm, volume, cpc, concurrence, intent, enchere_basse, enchere_haute, serie, 'radar', 2
      FROM ${t("radar")}` : ""}),
    u AS (SELECT * FROM x WHERE volume > 0 AND cpc > 0 QUALIFY ROW_NUMBER() OVER (PARTITION BY location_code, keyword_norm ORDER BY rang, collected_at DESC) = 1)
  SELECT location_code, keyword, volume, cpc, concurrence, intent, enchere_basse, enchere_haute, serie, source FROM u
  WHERE volume >= @volume AND cpc >= @cpc AND concurrence >= @concurrence ORDER BY volume DESC, keyword`;
}
