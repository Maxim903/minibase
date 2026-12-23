// Graphiques en SVG, convertis en PNG par resvg (sans navigateur). Une couleur de données ; le texte reste à l'encre.
"use strict";
const { Resvg } = require("@resvg/resvg-js");

const ENCRE = "#1b2740", DOUX = "#55617a", GRILLE = "#e1e6ed", BLEU = "#2f5d9b", PALE = "#b9c9df";
const W = 900;
const xml = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const nombre = (n) => Math.round(n).toString().replace(/\B(?=(\d{3})+$)/g, "\u202f");
const texte = (x, y, s, o = {}) => `<text x="${x}" y="${y}" font-family="Carlito,Calibri,sans-serif" font-size="${o.z || 15}" `
  + `fill="${o.c || ENCRE}" text-anchor="${o.a || "start"}" font-weight="${o.w || 400}">${xml(s)}</text>`;
const ligne = (x1, y1, x2, y2, o = {}) => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${o.c || DOUX}" `
  + `stroke-width="${o.e || 1}"${o.tirets ? ' stroke-dasharray="6 4"' : ""}/>`;
const svg = (h, corps) => ({ largeur: W, hauteur: h, svg: `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${h}" `
  + `viewBox="0 0 ${W} ${h}"><rect width="${W}" height="${h}" fill="#fff"/>${corps}</svg>` });

/** Pas « rond » donnant 3 à 6 graduations. */
function echelle(max) {
  const brut = Math.max(max, 1) / 4, p = 10 ** Math.floor(Math.log10(brut));
  const pas = Math.max(1, [1, 2, 2.5, 5, 10].map((k) => k * p).find((k) => k >= brut));
  return { pas, haut: Math.ceil((max * 1.08) / pas) * pas };
}

function courbe(serie, { mois, rupture }) {
  const H = 360, G = 74, D = 78, T = 34, B = 40, cles = Object.keys(serie), v = Object.values(serie), n = v.length - 1;
  const { pas, haut } = echelle(Math.max(...v));
  const X = (i) => G + (i * (W - G - D)) / n, Y = (q) => H - B - (q / haut) * (H - T - B);
  let b = "";
  for (let q = 0; q <= haut; q += pas) b += ligne(G, Y(q), W - D, Y(q), { c: GRILLE }) + texte(G - 8, Y(q) + 5, nombre(q), { a: "end", c: DOUX, z: 14 });
  cles.forEach((m, i) => { if (m.endsWith("-01")) b += ligne(X(i), H - B, X(i), H - B + 5) + texte(X(i), H - B + 21, `janv. ${m.slice(0, 4)}`, { a: "middle", c: DOUX, z: 14 }); });
  const points = v.map((q, i) => `${X(i).toFixed(1)},${Y(q).toFixed(1)}`).join("L");
  b += `<path d="M${X(0)},${Y(0)}L${points}L${X(n)},${Y(0)}z" fill="${BLEU}" opacity=".1"/>`
    + `<path d="M${points}" fill="none" stroke="${BLEU}" stroke-width="2.4" stroke-linejoin="round"/>`;
  const point = (i) => `<circle cx="${X(i)}" cy="${Y(v[i])}" r="5" fill="${BLEU}" stroke="#fff" stroke-width="2"/>`;
  const pic = v.indexOf(Math.max(...v));
  if (pic !== n) {
    const a = X(pic) < G + 110 ? "start" : X(pic) > W - D - 110 ? "end" : "middle";
    b += point(pic) + texte(X(pic), Y(v[pic]) - 12, `${nombre(v[pic])} en ${mois(cles[pic])}`, { a, w: 700 });
  }
  b += point(n) + texte(X(n) + 10, Y(v[n]) + 1, nombre(v[n]), { w: 700 }) + texte(X(n) + 10, Y(v[n]) + 18, mois(cles[n], true), { z: 13, c: DOUX });
  if (rupture) {
    const x = X(cles.indexOf(rupture) - 0.5), a = x > G + 120 ? "end" : "start", d = a === "end" ? -8 : 8;
    b += ligne(x, T + 20, x, H - B, { tirets: true, e: 1.5 })
      + texte(x + d, T + 34, "Saut de niveau", { a, c: DOUX, z: 14 }) + texte(x + d, T + 51, mois(rupture, true), { a, c: DOUX, z: 14 });
  }
  return svg(H, b);
}

/** barres : [{nom, valeur, pale}] ; repere : {valeur, nom} */
function barres(lignes, { gauche = 250, repere } = {}) {
  const pas = 34, haut = repere ? 20 : 0, H = lignes.length * pas + (repere ? 34 : 12), droite = 90;
  const max = Math.max(...lignes.map((l) => l.valeur), repere?.valeur || 0, 1e-9), X = (q) => (q / max) * (W - gauche - droite);
  let b = "";
  lignes.forEach((l, i) => {
    const y = 6 + i * pas + haut, w = Math.max(X(l.valeur), 1), r = Math.min(4, w);
    b += texte(gauche - 12, y + 18, l.nom, { a: "end", z: 16 })
      + `<path d="M${gauche},${y + 3}h${w - r}a${r},${r} 0 0 1 ${r},${r}v${20 - 2 * r}a${r},${r} 0 0 1 -${r},${r}h-${w - r}z" fill="${l.pale ? PALE : BLEU}"/>`
      + texte(gauche + w + 9, y + 18, nombre(l.valeur), { w: 700, z: 16 });
  });
  if (repere) b += ligne(gauche + X(repere.valeur), 20, gauche + X(repere.valeur), H, { tirets: true, e: 1.5 })
    + texte(gauche + X(repere.valeur), 14, repere.nom, { a: "middle", c: DOUX, z: 14 });
  return svg(H, b + ligne(gauche, haut || 2, gauche, H - 2));
}

/** Douze colonnes, indice 100 = mois moyen ; en foncé, les mois à 110 ou plus. */
function saison(indices) {
  const H = 270, G = 20, B = 52, D = 110, max = Math.max(130, ...indices) * 1.02, larg = (W - G - D) / 12;
  const Y = (q) => H - B - (q / max) * (H - B - 24);
  const noms = ["Janv.", "Févr.", "Mars", "Avr.", "Mai", "Juin", "Juil.", "Août", "Sept.", "Oct.", "Nov.", "Déc."];
  let b = "";
  indices.forEach((v, i) => {
    const x = G + i * larg + larg / 2, h = Math.max(H - B - Y(v), 4);
    b += `<path d="M${x - 12},${H - B}v-${h - 4}a4,4 0 0 1 4,-4h16a4,4 0 0 1 4,4v${h - 4}z" fill="${v >= 110 ? BLEU : PALE}"/>`
      + texte(x, H - 6, v, { a: "middle", w: 700, z: 16 }) + texte(x, H - 29, noms[i], { a: "middle", c: DOUX });
  });
  return svg(H, b + ligne(G, H - B, W - D, H - B) + ligne(G, Y(100), W - D, Y(100), { tirets: true, e: 1.5 })
    + texte(W - D + 8, Y(100) + 5, "moyenne 100", { c: DOUX, z: 14 }));
}

/** Barre découpée : parts [[nom, valeur, couleur]] */
function parts(liste) {
  const total = liste.reduce((a, p) => a + p[1], 0);
  let x = 0, lx = 0, b = "";
  for (const [nom, v, couleur] of liste.filter((p) => p[1])) {
    const w = ((W - 4) * v) / total;
    b += `<rect x="${x}" y="2" width="${w - 2}" height="28" rx="4" fill="${couleur}"/>` + texte(x + 10, 22, v, { c: "#fff", w: 700, z: 17 })
      + `<rect x="${lx}" y="46" width="13" height="13" rx="2" fill="${couleur}"/>` + texte(lx + 20, 58, nom, { z: 16 });
    x += w;
    lx += 60 + nom.length * 8.2;
  }
  return svg(70, b);
}

function emplacement(titre, sousTitre, h = 250) {
  return svg(h, `<rect x="1" y="1" width="${W - 2}" height="${h - 2}" rx="6" fill="#f3f5f8" stroke="#b7c1cf" stroke-dasharray="8 6"/>`
    + texte(W / 2, h / 2 - 4, titre, { a: "middle", w: 700, z: 20 }) + texte(W / 2, h / 2 + 22, sousTitre, { a: "middle", c: DOUX, z: 16 }));
}

function couverture() {
  const w = 1190, h = 1684;
  let l = "";
  for (let i = 0; i < 26; i++) l += `<path d="M${520 + i * 30},0 C${700 + i * 22},260 ${420 + i * 34},520 ${760 + i * 26},860" fill="none" stroke="#fff" stroke-opacity="${(0.05 + i * 0.004).toFixed(3)}" stroke-width="1.2"/>`;
  return { largeur: w, hauteur: h, svg: `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><rect width="${w}" height="${h}" fill="#fff"/>`
    + `<rect width="${w}" height="860" fill="${ENCRE}"/><clipPath id="c"><rect width="${w}" height="860"/></clipPath><g clip-path="url(#c)">${l}</g><rect y="860" width="${w}" height="10" fill="#b48a3c"/></svg>` };
}

function png(g) {
  const image = new Resvg(g.svg, { fitTo: { mode: "width", value: Math.round(g.largeur * (g.largeur > 1000 ? 1.4 : 2.2)) }, font: { loadSystemFonts: true, defaultFontFamily: "Carlito" } });
  return { png: Buffer.from(image.render().asPng()), largeur: g.largeur, hauteur: g.hauteur };
}

module.exports = { courbe, barres, saison, parts, emplacement, couverture, png };
