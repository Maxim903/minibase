// Partie juridique du rapport « Le licenciement » : rédigée à partir des textes officiels, à valider par un juriste.
// Ne contient aucun chiffre de recherche (ils viennent des données). À la mise à jour : relire chaque source,
// puis changer verifieLe et valableJusquau. Après valableJusquau, le rapport affiche une alerte.
"use strict";
const CT='https://code.travail.gouv.fr/code-du-travail/',SP='https://www.service-public.gouv.fr/particuliers/vosdroits/';
const a=(n)=>`[${n}](${CT}${n.toLowerCase().replace(/[. ]/g,'')})`;
const CC1='https://www.courdecassation.fr/decision/69bad19bcdc6046d471a0bdc',CC2='https://www.courdecassation.fr/decision/69fad6a6cdc6046d47c06d5e';
module.exports={
verifieLe:'2026-12-23',
valableJusquau:'2026-12-31', // la convention CSP expire et la loi de finances peut changer la fiscalité
lead:'L’IA répond le plus souvent juste, mais oublie des exceptions décisives.',
constat:'**L’IA est solide sur la règle, fragile sur l’exception.** Onze affirmations sur 32 sont incomplètes et deux inexactes. Les oublis portent surtout sur les délais et les régimes protecteurs.',
decisions:['**Produire des contenus sur les exceptions**, là où l’IA s’arrête : délais particuliers, accident du travail, effets de la lettre de licenciement.','**Relire avant janvier 2027 les pages sur le CSP et sur la fiscalité des indemnités.** Les deux régimes peuvent changer au 1er janvier 2027 (partie « L’actualité du droit positif »).','**Publier avant les mois forts** repérés dans la saison de la demande (partie 2).','**Partir du calcul pour amener au conseil** : salaire de référence, convention collective, cumul des indemnités.','**Suivre les annonces de suppressions d’emplois.** Des noms d’entreprises provoquent des pics soudains dans les recherches.'],
fiches:{
indemnites:{droit:[`Deux sommes différentes. L’**indemnité légale** est due dès 8 mois d’ancienneté, sauf faute grave : 1/4 de mois par année jusqu’à dix ans, 1/3 ensuite (${a('L. 1234-9')}, ${a('R. 1234-2')}).`,`L’**indemnité pour licenciement sans cause réelle et sérieuse** suit le barème de l’article ${a('L. 1235-3')}, de 1 à 20 mois au plus selon l’ancienneté.`,`Le 18 mars 2026, la Cour de cassation a jugé que le salaire de référence du barème se détermine selon la formule la plus avantageuse, douze ou trois derniers mois. Le juge doit préciser le montant retenu ([n° 24-14.757](${CC1})).`],commentaire:'Les recherches mêlent les deux indemnités sous un même mot, « indemnité ». Le premier service à rendre est de les distinguer. La décision de mars 2026 fait du salaire de référence un point de discussion chiffrable, donc un sujet d’expertise.'},
economique:{droit:[`Le motif est défini à l’article ${a('L. 1233-3')}. La baisse d’activité s’apprécie sur un à quatre trimestres selon l’effectif.`,`L’adhésion au CSP rompt le contrat. Le délai de douze mois pour contester court alors **à compter de l’adhésion**, s’il a été mentionné dans la proposition (${a('L. 1233-67')}).`],commentaire:'C’est le sous-thème le plus exposé à l’actualité : la convention CSP en vigueur expire le 31 décembre 2026. Une page non mise à jour deviendrait vite trompeuse.'},
procedure:{droit:[`Entretien au moins cinq jours ouvrables après la **présentation** de la lettre (${a('L. 1232-2')}).`,`Une irrégularité de procédure ne se cumule pas avec l’indemnité pour absence de cause réelle et sérieuse, quelles que soient l’ancienneté et la taille de l’entreprise (Cass. soc., 6 mai 2026, [n° 25-12.673](${CC2}), publié).`],commentaire:'La demande vient aussi des employeurs, notamment des particuliers employeurs. Deux publics, donc deux contenus distincts.'},
faute:{droit:[`En matière disciplinaire, la sanction intervient entre deux jours ouvrables et un mois après l’entretien (${a('L. 1332-2')}).`,`La procédure s’engage dans les deux mois où l’employeur a connaissance de la faute, sauf poursuites pénales dans ce délai (${a('L. 1332-4')}).`],commentaire:'La faute se joue sur des délais courts, pour l’employeur comme pour le salarié. Un contenu utile donne d’abord le calendrier, puis la qualification.'},
inaptitude:{droit:[`Sans reclassement ni licenciement un mois après l’examen de reprise, l’employeur doit reprendre le versement du salaire (${a('L. 1226-4')}).`,`En cas d’accident du travail ou de maladie professionnelle, la rupture pendant l’arrêt n’est possible que pour faute grave ou impossibilité étrangère à l’accident (${a('L. 1226-9')}). À défaut, elle est nulle (${a('L. 1226-13')}).`],commentaire:'Le mot « piège », fréquent dans les recherches, exprime une inquiétude, pas une notion juridique. Un contenu utile nomme les droits concrets : reprise du salaire, indemnité spéciale, origine professionnelle ou non.'},
contestation:{droit:[`La rupture se conteste dans les douze mois de sa notification. Ce délai ne vaut pas pour les actions fondées sur la discrimination ou le harcèlement (${a('L. 1471-1')}).`,`Si le licenciement est nul, le barème est écarté et l’indemnité ne peut être inférieure aux salaires des six derniers mois (${a('L. 1235-3-1')}).`],commentaire:'C’est ici que l’erreur coûte le plus cher : un délai manqué ferme l’action.'},
},
// Risque de confusion entre l’expression des internautes et chaque terme professionnel (clés : termes de themes.json, en minuscules).
confusions:{
'licenciement abusif':`L’internaute dit « abusif » pour tout. Le droit sépare le licenciement sans cause réelle et sérieuse, soumis au barème (${a('L. 1235-3')}), et le licenciement nul, qui y échappe (${a('L. 1235-3-1')}).`,
'licenciement pour faute grave':`Toute faute n’est pas grave. La faute grave prive du préavis (${a('L. 1234-1')}) et de l’indemnité légale (${a('L. 1234-9')}).`,
'licenciement économique':`La cause tient à l’entreprise, pas à la personne du salarié (${a('L. 1233-3')}).`,
'licenciement pour inaptitude':`Un arrêt maladie n’est pas une inaptitude : seul le médecin du travail la déclare (${a('L. 4624-4')}).`,
'indemnité de licenciement':`L’indemnité légale (${a('L. 1234-9')}) ne se confond pas avec les sommes accordées si le licenciement est injustifié (${a('L. 1235-3')}).`,
'entretien préalable au licenciement':`Être convoqué n’est pas être licencié : la lettre part au plus tôt deux jours ouvrables après la date prévue de l’entretien (${a('L. 1232-6')}).`,
'rupture conventionnelle':`Elle suppose l’accord des deux parties. Ce n’est ni un licenciement ni une démission (${a('L. 1237-11')}).`,
'rupture de la période d\'essai':`Pendant l’essai, les règles du licenciement ne s’appliquent pas en principe (${a('L. 1231-1')}).`,
'abandon de poste':`Le salarié qui ne revient pas après mise en demeure est présumé démissionnaire, et non licencié (${a('L. 1237-1-1')}).`,
},
// Enseignements par sous-thème : tirés des fiches ci-dessus, sans règle nouvelle.
enseignements:{
indemnites:'séparer dès la première ligne l’indemnité légale et l’indemnité du barème. Un même mot cache deux calculs.',
economique:'dater chaque page. Les règles du CSP dépendent d’une convention à durée limitée.',
procedure:'écrire séparément pour l’employeur et pour le salarié, et compter le délai à partir de la présentation de la lettre.',
faute:'donner le calendrier avant la qualification. Les délais sont courts pour les deux parties.',
inaptitude:'demander d’abord si l’origine est professionnelle. La réponse change les droits du salarié.',
contestation:'afficher le délai pour agir en premier, avec ses exceptions.',
},
ia:{
releveLe:'2026-12-23',
bilan:[19,11,2], // exactes, incomplètes, inexactes
lead:'Nous avons relu les douze réponses données par Google (Aperçu IA et Mode IA) à six recherches, et comparé 32 affirmations au texte en vigueur.',
ecarts:[
['Entretien : cinq jours ouvrables entre la « réception » de la convocation et l’entretien (Aperçu IA, faute grave)',`Le délai court dès la **présentation** de la lettre recommandée, ou sa remise en main propre (${a('L. 1232-2')}). Le Mode IA donne la bonne règle.`,'Inexact','Mauvais calcul du délai, irrégularité plaidée à tort'],
['Le juge « peut » ordonner le remboursement des allocations chômage (Aperçu IA, licenciement abusif)',`Il l’**ordonne**, dans la limite de six mois (${a('L. 1235-4')}). Exception : ancienneté de moins de deux ans ou entreprise de moins de onze salariés (${a('L. 1235-5')}).`,'Inexact','L’employeur sous-estime son exposition'],
['Contestation : délai de douze mois, sans exception (les deux réponses, licenciement abusif)',`Ce délai ne s’applique pas aux actions pour discrimination ou harcèlement (${a('L. 1471-1')}) : cinq ans ([Service-Public](${SP}F2360), ${a('L. 1134-5')}).`,'Incomplet','Un salarié renonce à une action encore ouverte'],
['Contestation d’un licenciement économique : douze mois à compter de la notification (Aperçu IA)',`En cas d’adhésion au CSP, douze mois **à compter de l’adhésion** (${a('L. 1233-67')}). La réponse présente pourtant le CSP.`,'Incomplet','Délai calculé trop tard, action prescrite'],
['Motifs possibles pendant un arrêt maladie : faute, désorganisation, économique (Mode IA)',`En arrêt pour accident du travail ou maladie professionnelle : faute grave ou impossibilité étrangère à l’accident seulement (${a('L. 1226-9')}), sous peine de nullité (${a('L. 1226-13')}).`,'Incomplet','Licenciement nul, ou nullité non invoquée'],
['Un « motif flou » peut rendre le licenciement abusif (Mode IA)',`Si le salarié n’a pas demandé de précisions, l’insuffisance de motivation ne suffit pas, à elle seule (${a('L. 1235-2')}). La demande se fait dans les quinze jours (${a('R. 1232-13')}).`,'Incomplet','Le salarié laisse passer un délai très court'],
['Saisir le conseil de prud’hommes : étapes décrites sans coût (les deux réponses)',`Une contribution de 50 € est due, sauf aide juridictionnelle ([Service-Public](${SP}F2360)). À défaut, un mois pour régulariser.`,'Incomplet','Demande irrecevable'],
['Barème : montant calculé sur le « salaire mensuel brut de référence », sans définition (les deux réponses)',`Formule la plus avantageuse, douze ou trois derniers mois ([Cass. soc., 18 mars 2026](${CC1})).`,'Incomplet','Estimation faussée'],
['Notification économique : au moins sept jours ouvrables (Mode IA)',`Quinze jours ouvrables pour le licenciement individuel d’un cadre (${a('L. 1233-15')}). Règles propres à partir de dix salariés (${a('L. 1233-39')}).`,'Incomplet','Lettre envoyée trop tôt'],
['Priorité de réembauche d’un an « sous conditions » (Aperçu IA)',`Le salarié doit en faire la **demande** dans l’année qui suit la rupture (${a('L. 1233-45')}).`,'Incomplet','Droit perdu faute de demande'],
['Inaptitude professionnelle : indemnité légale doublée (Mode IA)',`Exact, sauf refus **abusif** du reclassement proposé (${a('L. 1226-14')}).`,'Incomplet','Refus mal mesuré par le salarié'],
['Faute : deux mois pour engager la procédure (Aperçu IA)',`Sauf si le fait a donné lieu, dans ce délai, à des poursuites pénales (${a('L. 1332-4')}). Le Mode IA le précise.`,'Incomplet','Limité'],
['Faute grave : indemnité de licenciement « Non » (Mode IA)',`Une convention collective, le contrat ou un usage peut la prévoir ([Service-Public](${SP}F133)).`,'Incomplet','Somme non réclamée']],
exactes:[
['Barème','Les seize lignes du tableau citées ; barème écarté en cas de nullité, minimum six mois ; un mois au plus pour la seule irrégularité de procédure ; réintégration si les deux parties l’acceptent',`${a('L. 1235-3')}, ${a('L. 1235-3-1')}, ${a('L. 1235-2')}`],
['Indemnité légale','Huit mois d’ancienneté ; un quart puis un tiers de mois ; salaire de référence le plus favorable ; préavis compté dans l’ancienneté',`${a('L. 1234-9')}, ${a('R. 1234-2')}, ${a('R. 1234-4')}, [F987](${SP}F987)`],
['Arrêt maladie','Licenciement possible s’il n’est pas fondé sur l’état de santé ; désorganisation avec remplacement définitif ; protection renforcée après un accident du travail (Aperçu IA)',`[F133](${SP}F133), ${a('L. 1226-9')}`],
['Motif économique','Quatre causes et seuils de un à quatre trimestres ; délais de cinq, sept et quinze jours ; PSE à partir de dix licenciements dans les entreprises de cinquante salariés ; CSP et 21 jours de réflexion ; administration informée sous huit jours',`${a('L. 1233-3')}, ${a('L. 1233-11')}, ${a('L. 1233-15')}, ${a('L. 1233-61')}, ${a('D. 1233-3')}, [F13819](${SP}F13819)`],
['Faute grave','Cinq jours après présentation (Mode IA) ; notification entre deux jours ouvrables et un mois ; pas de préavis ni d’indemnité, sauf règle plus favorable (Aperçu IA)',`${a('L. 1232-2')}, ${a('L. 1332-2')}, [F133](${SP}F133)`]],
lecture:['L’IA restitue bien la règle générale. Elle hiérarchise mal les exceptions, alors que ce sont elles qui décident d’un dossier : point de départ d’un délai, origine de l’arrêt, adhésion à un dispositif.','Pour un professionnel, la valeur se déplace. Rappeler la règle ne suffit plus. Qualifier la situation, vérifier le délai et chiffrer le bon salaire restent un travail de juriste.'],
},
actualite:{
lead:'Trois changements touchent directement ce que cherchent les internautes en France. Deux se jouent au 1er janvier 2027.',
points:[
['Contribution de 50 € aux prud’hommes',`En vigueur depuis le [1er mars 2026](https://code.travail.gouv.fr/actualite/saisir-le-conseil-de-prudhommes-une-contribution-de-50-depuis-le-1er-mars-2026). Bénéficiaires de l’aide juridictionnelle exonérés.`,'À indiquer dans toute page sur la contestation'],
['CSP','La convention est prolongée [jusqu’au 31 décembre 2026](https://www.unedic.org/actualites/le-contrat-de-securisation-professionnelle-csp-prolonge-jusqua-fin-2026). Nous n’avons trouvé aucun texte publié pour 2027.','Vérifier le Journal officiel avant toute procédure engagée en janvier'],
['Fiscalité des indemnités de rupture',`Les projets de budget pour 2027 prévoient un [plafond d’exonération d’un PASS](https://www.voltaire-avocats.com/fr/indemnites-de-rupture-les-projets-de-budgets-pour-2027-prevoient-une-refonte-des-exonerations-fiscales-et-sociales/) (48 060 € en 2026). Texte final non confirmé à cette date.`,'Ne rien affirmer avant la publication ; préparer une page de mise à jour']],
decisions:[`**Cass. soc., 18 mars 2026**, [n° 24-14.757](${CC1}), non publié au Bulletin. Le salaire de référence du barème se détermine selon la formule la plus avantageuse, avec prise en compte au prorata des primes annuelles dans le calcul sur trois mois. L’arrêt qui ne précise pas le salaire retenu est privé de base légale.`,`**Cass. soc., 6 mai 2026**, [n° 25-12.673](${CC2}), publié au Bulletin. L’indemnité pour irrégularité de procédure ne se cumule pas avec celle pour absence de cause réelle et sérieuse, quelles que soient l’ancienneté du salarié et la taille de l’entreprise.`],
lien:['Ces deux décisions portent sur le montant de l’indemnité, l’une des premières questions des internautes. Une note claire sur chacune donne une information que les douze réponses de l’IA relevées le 23 décembre 2026 ne contiennent pas.'],
},
plan:[
['Sous 15 jours','Relire toutes les pages citant le CSP, la fiscalité des indemnités et la saisine prud’homale','Changements possibles au 1er janvier 2027','Date de mise à jour affichée'],
['Janvier 2027','Publier une page « calculer son indemnité » qui distingue indemnité légale et barème, avec le salaire de référence','Le montant est une question centrale des internautes','Positions et citations IA'],
['1er trimestre 2027','Publier cinq réponses courtes sur les exceptions que l’IA oublie','Repérées dans le contrôle des réponses','Nombre de citations IA'],
['1er trimestre 2027','Tourner deux vidéos courtes sur les mêmes questions','YouTube cité pour les six recherches du 23 décembre 2026','Présence dans les sources IA'],
['Toute l’année','Suivre les annonces de restructuration de son bassin','Pics de recherches très brefs','Délai entre l’annonce et la note publiée'],
['Octobre 2027','Refaire ce rapport avec les mêmes formulations','Mesurer la tendance réelle','Évolution à périmètre constant']],
sources:`Les articles du Code du travail ont été lus sur [Code du travail numérique](https://code.travail.gouv.fr) (ministère du Travail) et les fiches sur [Service-Public](https://www.service-public.gouv.fr), le 23 décembre 2026. Les deux arrêts de 2026 ont été lus sur le site de la [Cour de cassation](https://www.courdecassation.fr). L’état du CSP et des projets de budget repose sur l’[Unédic](https://www.unedic.org/actualites/le-contrat-de-securisation-professionnelle-csp-prolonge-jusqua-fin-2026) et des sources professionnelles ([EY](https://www.avocats.ey.com/fr_fr/capital-humain/plfss-mesures-sociales-premiere-lecture-2027), [Voltaire Avocats](https://www.voltaire-avocats.com/fr/indemnites-de-rupture-les-projets-de-budgets-pour-2027-prevoient-une-refonte-des-exonerations-fiscales-et-sociales/)), consultées par leurs résumés.`,
};
