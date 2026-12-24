// Mise en page Word : un contenu (couverture + blocs) devient un document. Aucun chiffre ni texte de fond ici.
// Blocs : 'texte', h1, h2, h3, lead, ul, ol, small, guide, fig, table, box, trois, kpi, sign.
// Dans les textes : **gras**, __italique__, [texte](https://…).
"use strict";
const D=require('docx');
const {Paragraph,TextRun,Table,TableRow,TableCell,WidthType,ShadingType,BorderStyle,AlignmentType,ImageRun,HeadingLevel,PageBreak,Header,Footer,PageNumber,LevelFormat,ExternalHyperlink,InternalHyperlink,Bookmark,VerticalAlign,TabStopType,LeaderType,HorizontalPositionRelativeFrom,VerticalPositionRelativeFrom,TextWrappingType}=D;
const C={ink:'1B2740',soft:'55617A',green:'1E5B4B',amber:'8A5D0C',red:'8E1B2E',rule:'C9D1DC',pale:'EEF2F6',gold:'B48A3C',blue:'2F5D9B'};
const HF='Cambria',BF='Calibri',CW=9412;
const NB='\u00a0',NN='\u202f';
const ty=s=>s.replace(/ ([:;?!»%€$])/g,NB+'$1').replace(/« /g,'«'+NB).replace(/(\d) (?=\d{3}(\D|$))/g,'$1'+NN).replace(/\b(art\.|n°|L\.|R\.|D\.|soc\.) /gi,'$1'+NB).replace(/(\d{4})-(?=\d)/g,'$1\u2011');
let images={};
// **gras**, _italique_, [texte](url)
function runs(s,o={}){const out=[];const re=/(\*\*[^*]+\*\*|\[[^\]]+\]\(https?:[^)]+\)|__[^_]+__)/;for(const p of ty(s).split(re).filter(Boolean)){let m;
 if(p.startsWith('**'))out.push(new TextRun({...o,text:p.slice(2,-2),bold:true}));
 else if(p.startsWith('__'))out.push(new TextRun({text:p.slice(2,-2),italics:true,...o}));
 else if(m=p.match(/^\[([^\]]+)\]\((.+)\)$/))out.push(new ExternalHyperlink({link:m[2],children:[new TextRun({...o,text:m[1],color:C.blue,underline:{}})]}));
 else out.push(new TextRun({text:p,...o}))}return out}
const P=(s,o={},r={})=>new Paragraph({children:runs(s,r),...o});
const none={style:BorderStyle.NONE,size:0,color:'FFFFFF'},hair={style:BorderStyle.SINGLE,size:4,color:C.rule};
const NOB={top:none,bottom:none,left:none,right:none};
const VER={'Exact':C.green,'Incomplet':C.amber,'Inexact':C.red,'À vérifier':C.soft};
function cell(s,w,o={}){const ls=Array.isArray(s)?s:[s];return new TableCell({width:{size:w,type:WidthType.DXA},margins:{top:70,bottom:70,left:100,right:100},verticalAlign:o.v||VerticalAlign.TOP,shading:o.fill?{type:ShadingType.CLEAR,fill:o.fill,color:'auto'}:undefined,borders:o.borders||{top:hair,bottom:hair,left:none,right:none},
 children:ls.map(x=>P(String(x),{alignment:o.right?AlignmentType.RIGHT:AlignmentType.LEFT,spacing:{before:0,after:0,line:250},keepNext:o.keep},{size:o.size||19,color:o.color||C.ink,bold:o.bold}))})}
function table(b){const tot=b.w.reduce((a,x)=>a+x,0),w=b.w.map(x=>Math.round(x/tot*CW));w[w.length-1]+=CW-w.reduce((a,x)=>a+x,0);const R=new Set(b.right||[]);
 const head=new TableRow({tableHeader:true,cantSplit:true,children:b.head.map((h,i)=>cell(h,w[i],{fill:C.ink,color:'FFFFFF',bold:true,right:R.has(i),v:VerticalAlign.BOTTOM,borders:NOB,keep:true}))});
 const rows=b.rows.map((r,k)=>new TableRow({cantSplit:true,children:r.map((c,i)=>{const v=VER[c];return cell(c,w[i],{right:R.has(i),color:v,bold:!!v||(i===0&&!b.plain),fill:b.total&&k===b.rows.length-1?C.pale:undefined,keep:k===0||k===b.rows.length-2})})}));
 return new Table({width:{size:CW,type:WidthType.DXA},columnWidths:w,layout:D.TableLayoutType.FIXED,rows:[head,...rows]})}
function box(b){const col={note:C.gold,cle:C.ink,alerte:C.red}[b.kind||'note'];const kids=[];if(b.title)kids.push(P(b.title,{spacing:{before:0,after:60},keepNext:true},{bold:true,color:C.ink,size:22}));b.text.forEach((t,i)=>kids.push(P(t,{spacing:{before:0,after:i<b.text.length-1?80:0},keepNext:i<b.text.length-1},{size:21})));
 return new Table({width:{size:CW,type:WidthType.DXA},columnWidths:[CW],rows:[new TableRow({cantSplit:true,children:[new TableCell({width:{size:CW,type:WidthType.DXA},margins:{top:140,bottom:140,left:220,right:200},shading:{type:ShadingType.CLEAR,fill:C.pale,color:'auto'},borders:{top:none,bottom:none,right:none,left:{style:BorderStyle.SINGLE,size:24,color:col}},children:kids})]})]})}
function trois(b){const w=[1900,CW-1900];const L=[['La donnée',b.donnee],[b.ref||'Le droit positif',b.droit],['Le commentaire',b.commentaire]];
 return new Table({width:{size:CW,type:WidthType.DXA},columnWidths:w,rows:L.map(([a,t],i)=>new TableRow({cantSplit:true,children:[cell(a,w[0],{bold:true,size:20,fill:C.pale,keep:i<2}),cell(t,w[1],{size:20,keep:i<2})]}))})}
function kpi(b){const n=b.items.length,w=Array(n).fill(Math.floor(CW/n));w[n-1]+=CW-w.reduce((a,x)=>a+x,0);
 return new Table({width:{size:CW,type:WidthType.DXA},columnWidths:w,rows:[new TableRow({cantSplit:true,children:b.items.map((it,i)=>new TableCell({width:{size:w[i],type:WidthType.DXA},margins:{top:100,bottom:100,left:i?160:0,right:120},borders:{top:{style:BorderStyle.SINGLE,size:12,color:C.ink},bottom:hair,left:none,right:none},children:[P(it[0],{spacing:{before:0,after:20}},{font:HF,size:44,bold:true,color:C.ink}),P(it[1],{spacing:{before:0,after:0,line:240}},{size:19,color:C.soft})]}))})]})}
const gap=(n=120)=>new Paragraph({children:[],spacing:{before:0,after:0,line:n,lineRule:'exact'}});
let bm=0,toc=[];
function block(b){if(typeof b==='string')return[P(b,{spacing:{before:0,after:140,line:276}})];
 if(b.h1){const id='s'+(++bm);b={...b,h1:bm+'. '+b.h1};toc.push([b.h1,id,b.partie]);return[new Paragraph({heading:HeadingLevel.HEADING_1,pageBreakBefore:!b.suite,children:[new Bookmark({id,children:[new TextRun(ty(b.h1))]})]})]}
 if(b.h2)return[new Paragraph({heading:HeadingLevel.HEADING_2,pageBreakBefore:!!b.page,children:[new TextRun(ty(b.h2))]})];
 if(b.h3)return[new Paragraph({heading:HeadingLevel.HEADING_3,children:[new TextRun(ty(b.h3))]})];
 if(b.lead)return[P(b.lead,{spacing:{before:0,after:200,line:290}},{size:25,color:C.soft,font:HF})];
 if(b.ul)return b.ul.map(t=>P(t,{numbering:{reference:'puces',level:0},spacing:{before:0,after:80,line:270}}));
 if(b.ol)return b.ol.map(t=>P(t,{numbering:{reference:'num',instance:b.n,level:0},spacing:{before:0,after:100,line:270}}));
 if(b.small)return[P(b.small,{spacing:{before:60,after:160}},{size:18,color:C.soft})];
 if(b.guide)return[P(b.guide,{spacing:{before:0,after:140,line:270}},{italics:true,color:C.green})];
 if(b.fig){const {png,largeur:w,hauteur:h}=images[b.fig],W=628;return[P(b.title,{keepNext:true,spacing:{before:160,after:20}},{bold:true,size:22}),...(b.sub?[P(b.sub,{keepNext:true,spacing:{before:0,after:100}},{size:19,color:C.soft})]:[]),
  new Paragraph({keepNext:!!b.src,spacing:{before:0,after:60},children:[new ImageRun({type:'png',data:png,transformation:{width:W,height:Math.round(W*h/w)},altText:{name:b.fig,title:b.title,description:b.alt||b.title}})]}),...(b.src?[P(b.src,{spacing:{before:0,after:200}},{size:18,color:C.soft})]:[])]}
 if(b.table)return[...(b.title?[P(b.title,{keepNext:true,spacing:{before:160,after:100}},{bold:true,size:22})]:[]),table(b.table),...(b.src?[P(b.src,{spacing:{before:80,after:200}},{size:18,color:C.soft})]:[gap(200)])];
 if(b.box)return[gap(80),box(b.box),gap(220)];if(b.trois)return[trois(b.trois),gap(240)];if(b.kpi)return[kpi(b.kpi),gap(260)];
 if(b.sign)return[gap(300),new Paragraph({border:{top:{style:BorderStyle.SINGLE,size:12,color:C.gold,space:14}},spacing:{before:200,after:40},keepNext:true,children:[new TextRun({text:'Vantedge Legal Intelligence',font:HF,bold:true,size:32,color:C.ink})]}),...b.sign.map((t,i)=>P(t,{spacing:{before:0,after:40},keepNext:i<b.sign.length-1},{color:C.soft,size:21}))];
 throw Error(JSON.stringify(b).slice(0,80))}
/** contenu, images {clé: {png, largeur, hauteur}}, pages {signet: numéro} -> {octets, titres [[texte, signet]]} */
async function composer(c,lesImages,pages={}){images=lesImages;bm=0;toc=[];
const body=c.blocks.flatMap(block);
const W=t=>({color:'FFFFFF',...t});
const cover=[new Paragraph({spacing:{before:0,after:0},children:[new ImageRun({type:'png',data:images.couverture.png,transformation:{width:794,height:1123},altText:{name:'fond',title:'Fond de couverture',description:'Fond décoratif'},floating:{horizontalPosition:{relative:HorizontalPositionRelativeFrom.PAGE,offset:0},verticalPosition:{relative:VerticalPositionRelativeFrom.PAGE,offset:0},behindDocument:true,allowOverlap:true,wrap:{type:TextWrappingType.NONE}}}),new TextRun(W({text:'VANTEDGE',font:HF,bold:true,size:36,characterSpacing:80}))]}),
 P('Legal Intelligence',{spacing:{before:0,after:1300}},W({font:HF,size:26})),
 P(c.genre,{spacing:{before:0,after:360,line:300}},W({size:26})),P(c.titre,{spacing:{before:0,after:240}},W({font:HF,bold:true,size:64})),P(c.sousTitre,{spacing:{before:0,after:0,line:290}},W({font:HF,size:30})),
 new Paragraph({children:[],spacing:{before:0,after:0,line:Math.max(300,5400-760*Math.ceil(ty(c.titre).length/30)-300*Math.ceil(c.sousTitre.length/62)),lineRule:'exact'}}),
 ...(c.accroche||[]).map((t,i)=>P(t,{spacing:{before:0,after:i?260:60}},i?{size:20,color:C.soft}:{size:25,font:HF,color:C.ink})),
 ...c.fiche.map(([a,b])=>new Paragraph({tabStops:[{type:TabStopType.LEFT,position:2600}],indent:{left:2600,hanging:2600},spacing:{before:0,after:100},children:[new TextRun({text:ty(a)+'\t',color:C.soft,size:22}),new TextRun({text:ty(b),bold:true,size:22,color:C.ink})]})),gap(500),new Paragraph({border:{top:{style:BorderStyle.SINGLE,size:4,color:C.rule,space:10}},children:[new TextRun({text:'Vantedge Legal Intelligence',font:HF,bold:true,size:24,color:C.ink})]})];
const grand=t=>new Paragraph({pageBreakBefore:true,keepNext:true,spacing:{before:0,after:260},children:[new TextRun({text:ty(t),font:HF,bold:true,size:40,color:C.ink})]});
const bref=[grand('Les enseignements en bref'),...c.bref.flatMap(block)];
const som=[grand('Sommaire'),
 ...toc.flatMap(([t,id,q],i)=>[...(q&&q!==(toc[i-1]||[])[2]?[P(c.questions[q],{spacing:{before:i?170:0,after:c.reponses?.[q]?10:60},keepNext:true},{font:HF,bold:true,size:25}),...(c.reponses?.[q]?[P(c.reponses[q],{spacing:{before:0,after:70},keepNext:true},{size:20,color:C.soft})]:[])]:[]),new Paragraph({tabStops:[{type:TabStopType.RIGHT,position:CW,leader:LeaderType.DOT}],spacing:{before:0,after:60},indent:{left:260},children:[new InternalHyperlink({anchor:id,children:[new TextRun({text:ty(t)+'\t'+(pages[id]||''),size:22,color:C.ink})]})]})]),gap(200),...c.avant.flatMap(block)];
const st=(size,before,after,color=C.ink,font=HF)=>({run:{font,size,bold:true,color},paragraph:{spacing:{before,after},keepNext:true}});
const doc=new D.Document({creator:'Vantedge Legal Intelligence',title:c.titre+' - '+c.genre,description:c.sousTitre,
 styles:{default:{document:{run:{font:BF,size:22,color:C.ink,language:{value:'fr-FR'}}},heading1:st(40,0,200),heading2:st(28,280,120),heading3:st(23,200,80,C.blue,BF)},paragraphStyles:[{id:'Pied',name:'Pied de page Vantedge',basedOn:'Normal',run:{size:17,color:C.soft,font:BF}}]},
 numbering:{config:[{reference:'puces',levels:[{level:0,format:LevelFormat.BULLET,text:'•',alignment:AlignmentType.LEFT,style:{paragraph:{indent:{left:400,hanging:260}},run:{color:C.gold}}}]},{reference:'num',levels:[{level:0,format:LevelFormat.DECIMAL,text:'%1.',alignment:AlignmentType.LEFT,style:{paragraph:{indent:{left:460,hanging:460}},run:{bold:true,color:C.ink}}}]}]},
 sections:[{properties:{titlePage:true,page:{size:{width:11906,height:16838},margin:{top:1360,bottom:1200,left:1247,right:1247,header:600,footer:520}}},
 headers:{first:new Header({children:[new Paragraph({children:[]})]}),default:new Header({children:[new Paragraph({tabStops:[{type:TabStopType.RIGHT,position:CW}],border:{bottom:{style:BorderStyle.SINGLE,size:4,color:C.rule,space:6}},children:[new TextRun({text:'Vantedge Legal Intelligence',bold:true,size:18,color:C.ink}),new TextRun({text:'\t'+ty(c.courant),size:18,color:C.soft})]})]})},
 footers:{first:new Footer({children:[new Paragraph({children:[]})]}),default:new Footer({children:[new Paragraph({tabStops:[{type:TabStopType.RIGHT,position:CW}],style:'Pied',children:[new TextRun({text:ty(c.pied),size:17,color:C.soft}),...['\tPage ',PageNumber.CURRENT,' sur ',PageNumber.TOTAL_PAGES].map(x=>new TextRun({children:[x],size:17,color:C.soft}))]})]})},
 children:[...cover,...bref,...som,...body]}]});
return {octets:await D.Packer.toBuffer(doc),titres:toc.map(([t,i])=>[ty(t),i])};
}
module.exports={composer,typo:ty};
