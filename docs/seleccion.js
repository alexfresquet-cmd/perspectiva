// Elige las noticias de portada y los titulares que más se diferencian.
// Sin IA: compara palabras, así que a veces se equivoca. Pruebas: node --test
(raiz => {
'use strict';
const VACIAS = new Set(`a al algo ante antes asi aun aunque cada como con contra cual cuando de del desde donde dos el ella ellos en entre era es esa ese eso esta este esto estos estas ha han hasta hay la las le les lo los mas me mi muy ni no nos o otra otro para pero por porque que quien se segun ser si sin sobre son su sus tambien tan te tiene tras tres tu un una uno unos y ya dia dias hoy ayer nuevo nueva primer primera hace van va fue sera puede
amb als dels per uns unes els i mes com pel pels seva seu seus aquest aquesta`.split(/\s+/));

// Misma raíz que motor/recoger.py: siete letras, sin acentos ni plural.
function palabras(texto) {
  const plano = (texto || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  return (plano.match(/[a-z0-9]{2,}/g) || []).filter(p => !VACIAS.has(p)).map(p => p.length > 4 ? p.slice(0, 7).replace(/s+$/, '') : p);
}
const suma = m => Math.sqrt([...m.values()].reduce((t, x) => t + x * x, 0)) || 1;
function coseno(a, b) {
  let t = 0;
  for (const [p, x] of a) t += x * (b.get(p) || 0);
  return t / (suma(a) * suma(b));
}

// Peso de cada palabra: cuántos titulares de la noticia la usan, y lo rara que es en la edición.
function vectores(noticias) {
  const docs = noticias.map(n => {
    const c = new Map(), titulares = n.fuentes.map(f => f.titular);
    for (const t of titulares) for (const p of new Set(palabras(t))) c.set(p, (c.get(p) || 0) + 1 / titulares.length);
    return c;
  });
  const df = new Map();
  for (const c of docs) for (const p of c.keys()) df.set(p, (df.get(p) || 0) + 1);
  return docs.map(c => new Map([...c].map(([p, x]) => [p, x * Math.log((docs.length + 1) / df.get(p))])));
}

const MISMO_TEMA = 0.12, MAX_MUNDO = 5, MAX_OTRAS = 3, LOCALES = 2;

/** Las noticias del día, en orden: internacionales por relevancia y, al final, las de cerca. */
function lasDeHoy(mundo, local, total = 10) {
  const relevancia = n => n.relevancia ?? n.medios ?? n.fuentes.length;
  const orden = l => [...l].sort((a, b) => relevancia(b) - relevancia(a));
  // Sin traducción no se puede saber si una noticia en inglés repite otra en español.
  const candidatas = orden(mundo.filter(n => n.idioma !== 'en' && n.categoria !== 'Noticias positivas'));
  const cercanas = orden(local);
  const todas = [...candidatas, ...cercanas], v = new Map(vectores(todas).map((x, i) => [todas[i], x]));
  const elegidas = [], porCategoria = {};
  const nueva = n => elegidas.every(e => coseno(v.get(n), v.get(e)) < MISMO_TEMA);
  const llenar = (lista, hasta, tope) => {
    for (const n of lista) {
      if (elegidas.length >= hasta) return;
      const c = n.ambito_local || n.categoria;
      if ((porCategoria[c] || 0) >= tope(c) || elegidas.includes(n) || !nueva(n)) continue;
      porCategoria[c] = (porCategoria[c] || 0) + 1;
      elegidas.push(n);
    }
  };
  llenar(candidatas, total - Math.min(LOCALES, cercanas.length), c => c === 'Mundo' ? MAX_MUNDO : MAX_OTRAS);
  llenar(cercanas, total, () => 1);
  llenar(candidatas, total, () => Infinity);
  return elegidas;
}

const parecido = (a, b) => {
  const comunes = [...a].filter(p => b.has(p)).length;
  return comunes / (a.size + b.size - comunes || 1);
};

// Titulares prácticos: no aportan otro ángulo.
const PRACTICO = /a qu[eé] hora|d[oó]nde (ver|verlo)|en directo|[uú]ltima hora/i;

/** Hasta `maximo` fuentes con titulares muy distintos entre sí, sin contar las que parecen de otro hecho. */
function contrastes(n, maximo = 3) {
  const cuenta = {};
  for (const f of n.fuentes) cuenta[f.idioma || 'es'] = (cuenta[f.idioma || 'es'] || 0) + 1;
  const idioma = Object.keys(cuenta).sort((a, b) => cuenta[b] - cuenta[a])[0];
  const fuentes = n.fuentes.filter(f => (f.idioma || 'es') === idioma && !PRACTICO.test(f.titular)).map(f => ({f, p: new Set(palabras(f.titular))}));
  if (fuentes.length < 3) return [];
  // Un titular debe llevar las palabras que más repiten los demás; si no, puede ser otra noticia mal agrupada.
  const veces = new Map();
  for (const {p} of fuentes) for (const x of p) veces.set(x, (veces.get(x) || 0) + 1);
  const tope = Math.max(...veces.values()), clave = [...veces].filter(([, x]) => x === tope).map(([p]) => p);
  const validas = fuentes.filter(({p}) => clave.every(x => p.has(x)));
  if (validas.length < 3) return [];
  const titulo = new Set(palabras(n.titulo));
  const elegidas = [];
  while (elegidas.length < maximo) {
    const contra = [titulo, ...elegidas.map(e => e.p)];
    const mejor = validas.filter(x => !elegidas.includes(x))
      .map(x => ({x, s: Math.max(...contra.map(c => parecido(x.p, c)))})).sort((a, b) => a.s - b.s)[0];
    if (!mejor || mejor.s > 0.34) break;
    elegidas.push({...mejor.x, s: mejor.s});
  }
  return elegidas.map(e => ({fuente: e.f, parecido: e.s}));
}

const api = {palabras, lasDeHoy, contrastes};
if (typeof module === 'object') module.exports = api; else raiz.Seleccion = api;
})(globalThis);
