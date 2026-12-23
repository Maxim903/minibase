// node generer.js <donnees.json> <sortie.docx>, appelé par rapport_theme.py.
// donnees.json : {donnees, pages} ; donnees = null produit le modèle vierge.
// Dernière ligne affichée : {"titres": [[titre, signet]], "droit": bool}, pour le sommaire.
"use strict";
const fs = require("fs"), path = require("path");
const G = require("./graphiques.js");
const { composer } = require("./mise-en-page.js");

/** Partie juridique rédigée et sourcée du thème, si elle existe. */
function contenuJuridique(cle) {
  if (!/^[a-z0-9-]{1,60}$/.test(cle)) throw new Error("thème invalide");
  const fichier = path.join(__dirname, "contenus", `${cle}.js`);
  return fs.existsSync(fichier) ? require(fichier) : null;
}

async function main([entree, sortie]) {
  const { donnees, pages } = JSON.parse(fs.readFileSync(entree, "utf8"));
  let contenu, figures, droit = null;
  if (donnees) {
    droit = contenuJuridique(donnees.theme.cle);
    ({ contenu, figures } = require("./rapport.js").construire(donnees, droit));
  } else {
    contenu = require("./modele.js");
    figures = {
      p1: G.emplacement("Insérer ici : Courbe mensuelle sur 60 mois", "Périmètre constant de formulations, hors termes anormaux"),
      p2: G.emplacement("Insérer ici : Barres horizontales par sous-thème", "Recherches mensuelles moyennes, 12 derniers mois"),
      p3: G.emplacement("Insérer ici : Indice de saisonnalité", "12 colonnes, moyenne annuelle = 100", 200),
      p4: G.emplacement("Insérer ici : Départements, pour 100 000 habitants", "Avec le repère national"),
      p5: G.emplacement("Insérer ici : Bilan du contrôle juridique", "Nombre d’affirmations exactes, incomplètes, inexactes", 120),
    };
  }
  const images = Object.fromEntries(Object.entries({ ...figures, couverture: G.couverture() }).map(([k, g]) => [k, G.png(g)]));
  const { octets, titres } = await composer(contenu, images, pages);
  fs.writeFileSync(sortie, octets);
  console.log(JSON.stringify({ titres, droit: Boolean(droit) }));
}

main(process.argv.slice(2)).catch((e) => { console.error(e.stack); process.exit(1); });
