const test = require('node:test'), assert = require('node:assert');
const {lasDeHoy, contrastes} = require('../docs/seleccion.js');

const noticia = (titulo, relevancia, mas = {}) => ({
  id: titulo, titulo, categoria: 'Mundo', idioma: 'es', relevancia,
  fuentes: [titulo, ...(mas.otros || [])].map((titular, i) => ({medio: 'Medio ' + i, titular, idioma: mas.idioma || 'es'})), ...mas});
const TEMAS = ['volcán Islandia', 'elecciones Chile', 'huelga trenes', 'vacuna malaria', 'sequía Kenia', 'aranceles acero', 'cumbre clima', 'satélite lunar'];

test('no repite tema y se queda con la más relevante', () => {
  const r = lasDeHoy([noticia('Papa pide paz para Gaza y Sudán', 5), noticia('El Papa reza por la paz en Gaza', 9),
    ...TEMAS.map((t, i) => noticia(t, i / 10))], []);
  assert.deepEqual(r.filter(n => n.titulo.includes('Papa')).map(n => n.relevancia), [9]);
});

test('reserva dos huecos para las de cerca, de zonas distintas, y no pasa de diez', () => {
  const mundo = ['Mundo', 'Economía', 'Cultura'].flatMap(c => TEMAS.map((t, i) => noticia(c[0] + i, 9 - i, {categoria: c})));
  const local = [['Barcelona', 'mercat Gràcia'], ['Barcelona', 'metro averiado'], ['España', 'Congreso presupuestos']]
    .map(([z, t]) => noticia(t, 1, {categoria: 'Local', ambito_local: z}));
  const r = lasDeHoy(mundo, local);
  assert.equal(r.length, 10);
  assert.deepEqual(r.slice(-2).map(n => n.ambito_local), ['Barcelona', 'España']);
  assert.ok(r.filter(n => n.categoria === 'Mundo').length <= 5);
});

test('las que solo están en inglés y las positivas no ocupan portada', () => {
  assert.deepEqual(lasDeHoy([noticia('Pope prays', 9, {idioma: 'en'}), noticia('Rescatan a un perro', 8, {categoria: 'Noticias positivas'})], []), []);
});

test('funciona con ediciones antiguas sin relevancia y sin noticias', () => {
  assert.equal(lasDeHoy([noticia('volcán Islandia', undefined)], []).length, 1);
  assert.deepEqual(lasDeHoy([], []), []);
});

test('contrasta titulares distintos y descarta los que parecen de otro hecho', () => {
  const n = noticia('Trump decidirá si interviene en Cuba', 5, {otros: ['China pide el fin de las amenazas contra Cuba',
    'Trump decidirá si interviene en Cuba pronto', 'Vuelve la nieve a los Alpes', 'Cuba: a qué hora habla Trump']});
  assert.deepEqual(contrastes(n).map(c => c.fuente.titular), ['China pide el fin de las amenazas contra Cuba']);
});

test('con menos de tres medios no hay contraste', () => {
  assert.deepEqual(contrastes(noticia('Cuba y Trump', 5, {otros: ['China defiende Cuba']})), []);
});
