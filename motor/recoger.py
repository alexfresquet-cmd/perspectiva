#!/usr/bin/env python3
"""Motor de Perspectiva: recoge titulares RSS, agrupa los que cuentan el mismo
hecho y escribe la edición que leen la web y la app. Sin IA y sin dependencias.

Se ejecuta cada hora para no perder noticias que los medios retiran pronto de su
RSS, pero solo escribe una edición al día, durante la noche (ver HORA_LISTA).

Uso: python motor/recoger.py --salida salida [--anterior carpeta] [--forzar]
"""
import argparse, gzip, hashlib, html, json, math, re, sys, unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

MADRID = ZoneInfo('Europe/Madrid')
AQUI = Path(__file__).parent
HORA_LISTA = 6    # hora de Madrid a la que la edición debe estar lista
MARGEN = 10       # horas de antelación: GitHub llega a pasar 5 horas sin ejecutar el robot
HORAS_EDICION = 24  # una noticia entra si algún medio la publicó en este plazo
HORAS = {'Noticias positivas': 72}                     # antigüedad máxima guardada, por categoría
HORAS_NORMAL = 48
HORAS_SANT_ANDREU = 24 * 14                            # el barrio publica poco
MAX_CATEGORIA = {'Mundo': 45, 'Economía': 40, 'Tecnología': 35, 'Noticias positivas': 15}
MAX_NORMAL = 20
MAX_AMBITO = 25
MAX_FUENTES = 15
UMBRAL = 0.24         # parecido mínimo de un artículo con su grupo
UMBRAL_FUSION = 0.55  # parecido mínimo entre dos grupos para unirlos
PESO_OTRO_IDIOMA = 0.5
AGENTE = 'Mozilla/5.0 (compatible; PerspectivaRSS/1.0)'

VACIAS = set('''a al algo ante antes asi aun aunque cada como con contra cual cuando de del desde donde dos
el ella ellos en entre era es esa ese eso esta este esto estos estas ha han hasta hay la las le les lo los mas
me mientras mi muy nada ni no nos o otra otro para pero poco por porque que quien se segun ser si sin sobre
son su sus tambien tan te tiene tras tres tu un una uno unos y ya anos ano dia dias hoy ayer nuevo nueva
nuevos nuevas primer primera hace van va fue sera puede video fotos directo ultima hora minuto
amb als dels per una uns unes el els les i que no es son mes com del pel pels seva seu seus aquest aquesta
the a an of to in on for and or is are was were be been as at by from with that this it its his her their
after before over into out up down new says say said will has have had not but who what how why more than
about amid you your we our they he she news year years day week live'''.split())
DEPORTE = re.compile(r'/(deportes?|esports?|sports?|futbol|football|baloncesto|formula-?1|motor|tenis)/|/(sport|deportes)[-/]', re.I)
RUIDO = re.compile(r'/(horoscopo|loteria|loterias|sorteos?|pasatiempos|recetas|ofertas?|descuentos|shopping|compras|escaparate)[/-]', re.I)
RUIDO_TITULO = re.compile(r'hor[oó]scopo|comprobar (la )?loter[ií]a|n[uú]meros premiados|crucigrama|sudoku|^[uú]ltimas noticias \||^as[ií] te hemos contado|^betev[eé] not[ií]cies|^felices fiestas$|santoral', re.I)
BARRIOS = re.compile(r"sant andreu(?! (de la barca|de llavaneres|salou))|la sagrera|bon pastor|trinitat vella|bar[oó] de viver|congr[eé]s i els indians|\bnavas\b(?= .{0,40}barcelona)", re.I)


# Titulares gancho («Ana, 91 años: "…"», «Los expertos coinciden…»): solo pasan si los cuentan varios medios.
CEBO = re.compile(r'^[^:«"“]{3,70}(, \d+ años|, [a-záéíóúñç ]+)[^:]{0,40}:? ?[:,] ?[«"“]|\b(expert[oa]s?|oftalmólogos|abogad[oa]s?) (en \w+ )?coinciden|^¿sabes|^convierte tu|\(WATCH\)|good news in history', re.I)
MAX_SUELTAS_MEDIO = 4  # noticias de un solo medio por sección, para que ninguno la acapare
# Las webs de tecnología también publican cine y series.
OCIO = re.compile(r'\b(series? (de|sobre)|pel[ií]culas?|peli|tr[aá]iler|temporada|cine|films?|movies?|HBO|Netflix|Disney|Harry Potter|actor|actriz)\b', re.I)
TECNO = re.compile(r'/(smartlife|tecnologia|tecnología|tech|technology|gadgets|inteligencia-artificial|ai)/', re.I)


def limpiar(texto):
    texto = re.sub(r'<[^>]+>', ' ', html.unescape(html.unescape(texto or '')))
    return re.sub(r'\s+', ' ', texto).strip()


def recortar(texto, n=240):
    if len(texto) <= n:
        return texto
    return texto[:n].rsplit(' ', 1)[0].rstrip(' ,;:.') + '…'


def palabras(texto):
    plano = unicodedata.normalize('NFD', texto.lower())
    plano = ''.join(c for c in plano if unicodedata.category(c) != 'Mn')
    # Raíz simple: siete letras bastan para unir plurales y conjugaciones.
    return [p[:7].rstrip('s') if len(p) > 4 else p
            for p in re.findall(r'[a-z0-9]{2,}', plano) if p not in VACIAS]


def url_limpia(url):
    p = urlsplit(url.strip())
    consulta = '' if re.search(r'utm_|ref=|rss|at_medium|traffic_source', p.query) else p.query
    esquema = 'https' if p.scheme == 'http' else p.scheme
    return urlunsplit((esquema, p.netloc, p.path, consulta, ''))


def fecha(texto):
    if not texto:
        return None
    try:
        d = parsedate_to_datetime(texto.strip())
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(texto.strip().replace('Z', '+00:00'))
        except ValueError:
            return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def nombre(el):
    return el.tag.rsplit('}', 1)[-1].lower() if isinstance(el.tag, str) else ''


def leer_feed(datos, fuente, ahora):
    """Convierte un RSS o Atom en artículos. Lo que no trae fecha se descarta."""
    raiz = ET.fromstring(datos)
    salida = []
    for item in (e for e in raiz.iter() if nombre(e) in ('item', 'entry')):
        campos = {}
        for hijo in item:
            n = nombre(hijo)
            valor = (hijo.text or '').strip()
            if n == 'link' and not valor and hijo.get('rel', 'alternate') == 'alternate':
                valor = hijo.get('href', '')
            if valor:
                campos.setdefault(n, valor)
        titulo = limpiar(campos.get('title'))
        url = url_limpia(campos.get('link') or campos.get('guid') or '')
        cuando = fecha(campos.get('pubdate') or campos.get('published') or campos.get('updated') or campos.get('date'))
        if len(titulo) < 15 or not url.startswith('https://') or not cuando:
            continue
        if DEPORTE.search(url) or RUIDO.search(url) or RUIDO_TITULO.search(titulo):
            continue
        # Los diarios económicos mezclan tecnología en su portada: manda la sección de la URL.
        categoria = 'Tecnología' if fuente['categoria'] == 'Economía' and TECNO.search(url) else fuente['categoria']
        if categoria == 'Tecnología' and OCIO.search(titulo):
            categoria = 'Cultura'
        salida.append({
            'url': url, 'titulo': titulo,
            'extracto': recortar(limpiar(campos.get('description') or campos.get('summary'))),
            'publicado': min(cuando, ahora).isoformat(timespec='seconds'),
            'medio': fuente['medio'], 'pais': fuente['pais'], 'categoria': categoria,
            'ambito': fuente.get('ambito'), 'idioma': fuente.get('idioma', 'es'),
        })
    return salida


def descargar(fuente, ahora):
    try:
        pet = urllib.request.Request(fuente['url'], headers={
            'User-Agent': AGENTE, 'Accept': 'application/rss+xml, application/atom+xml, application/xml, text/xml, */*'})
        with urllib.request.urlopen(pet, timeout=20) as r:
            datos = r.read(5_000_000)
        if datos[:2] == b'\x1f\x8b':  # algunos servidores comprimen sin que se les pida
            datos = gzip.decompress(datos)
        return fuente, leer_feed(datos.lstrip(), fuente, ahora), None
    except Exception as e:  # una fuente caída nunca debe parar la edición
        return fuente, [], f'{type(e).__name__}: {e}'[:160]


def caduca(a):
    if a.get('ambito') == 'Sant Andreu':
        return HORAS_SANT_ANDREU
    return HORAS.get(a['categoria'], HORAS_NORMAL)


def edad(a, ahora):
    return (ahora - datetime.fromisoformat(a['publicado'])).total_seconds() / 3600


def agrupar(articulos):
    """Une artículos parecidos (TF-IDF y coseno, con enlace medio)."""
    docs = []
    for a in articulos:
        c = Counter()
        for p in palabras(a['titulo']):
            c[p] += 2
        for p in palabras(a['extracto'])[:30]:
            c[p] += 1
        docs.append(c)
    df = Counter(p for c in docs for p in c)
    n = len(docs)
    vectores = []
    for c in docs:
        v = {p: min(f, 3) * math.log((n + 1) / df[p]) for p, f in c.items()}
        norma = math.sqrt(sum(x * x for x in v.values())) or 1
        vectores.append({p: x / norma for p, x in v.items()})
    grupos, indice = [], defaultdict(set)
    orden = sorted(range(n), key=lambda i: (articulos[i]['publicado'], articulos[i]['url']))
    for i in orden:
        t = datetime.fromisoformat(articulos[i]['publicado'])
        votos = Counter()
        for p, _ in sorted(vectores[i].items(), key=lambda x: -x[1])[:12]:
            votos.update(indice[p])
        mejor, valor = None, UMBRAL
        for g, comunes in votos.items():
            if comunes < 2:
                continue
            miembros = grupos[g]
            if t - datetime.fromisoformat(articulos[miembros[-1]]['publicado']) > timedelta(hours=36):
                continue
            s = sum(sum(x * vectores[j].get(p, 0) for p, x in vectores[i].items()) for j in miembros) / len(miembros)
            if s > valor:
                mejor, valor = g, s
        if mejor is None:
            mejor = len(grupos)
            grupos.append([])
        grupos[mejor].append(i)
        for p in vectores[i]:
            indice[p].add(mejor)
    return [[articulos[i] for i in g] for g in fusionar(grupos, vectores, articulos)]


def fusionar(grupos, vectores, articulos):
    """Une grupos que siguen el mismo tema con titulares distintos."""
    def centro(g):
        c = Counter()
        for i in g:
            c.update(vectores[i])
        norma = math.sqrt(sum(x * x for x in c.values())) or 1
        return {p: x / norma for p, x in c.items()}
    grandes = sorted((g for g in grupos if len(g) > 1), key=len, reverse=True)
    hechos = []
    for g in grandes:
        c, medio = centro(g), sorted(articulos[i]['publicado'] for i in g)[len(g) // 2]
        for h in hechos:
            horas = abs((datetime.fromisoformat(medio) - datetime.fromisoformat(h['medio'])).total_seconds()) / 3600
            if horas <= 24 and sum(x * h['centro'].get(p, 0) for p, x in c.items()) >= UMBRAL_FUSION:
                h['miembros'] += g
                h['centro'] = centro(h['miembros'])
                break
        else:
            hechos.append({'miembros': list(g), 'centro': c, 'medio': medio})
    return [h['miembros'] for h in hechos] + [g for g in grupos if len(g) == 1]


def relevancia(medios, paises, horas):
    """Cuántos medios y países lo cuentan, perdiendo peso con las horas."""
    return (medios + 0.5 * (paises - 1)) * math.exp(-horas / 48)


def historia(grupo, ahora):
    # Un artículo por medio: el más reciente.
    por_medio = {}
    for a in sorted(grupo, key=lambda a: a['publicado']):
        por_medio[a['medio']] = a
    arts = sorted(por_medio.values(), key=lambda a: a['publicado'], reverse=True)
    generales = [a for a in arts if a['categoria'] != 'Local']
    base = generales or arts
    votos = Counter(a['categoria'] for a in base)
    # «Mundo» es la sección comodín: si parte de los medios la llevan a otra más concreta, manda esa.
    concretas = {c: v for c, v in votos.items() if c != 'Mundo' and v >= 0.4 * len(base)}
    categoria = max(concretas or votos, key=lambda c: (votos[c], c))
    en_espanol = [a for a in arts if a['idioma'] == 'es'] or arts
    # Título: el que más palabras comparte con los demás, para no elegir el más extremo.
    comunes = Counter(p for a in arts for p in set(palabras(a['titulo'])))
    def tipico(a):
        ps = set(palabras(a['titulo']))
        return sum(comunes[p] - 1 for p in ps) / (len(ps) or 1), a['publicado']
    guia = max(en_espanol, key=tipico)
    entradilla = guia['extracto'] or next((a['extracto'] for a in en_espanol if a['extracto']), '')
    paises = sorted({a['pais'] for a in arts})
    ultima = arts[0]['publicado']
    h = {
        'id': hashlib.sha1(min(grupo, key=lambda a: (a['publicado'], a['url']))['url'].encode()).hexdigest()[:12],
        'categoria': categoria, 'region': ' · '.join(paises[:4]),
        'fecha': datetime.fromisoformat(ultima).astimezone(MADRID).date().isoformat(),
        'publicado': ultima, 'portada': False,
        'titulo': guia['titulo'], 'entradilla': entradilla, 'idioma': guia['idioma'],
        'medios': len(arts),
        'relevancia': round(relevancia(len(arts), len(paises), edad(arts[0], ahora))
                            * (1 if any(a['idioma'] != 'en' for a in arts) else PESO_OTRO_IDIOMA), 3),
        'fuentes': [{'medio': a['medio'], 'pais': a['pais'], 'fecha': a['publicado'], 'url': a['url'],
                     'titular': a['titulo'], 'extracto': a['extracto'], 'idioma': a['idioma'],
                     'orientacion': None} for a in arts[:MAX_FUENTES]],
    }
    return h, (None if generales else ambito(arts))


def ambito(arts):
    """El ámbito local más cercano que mencione alguna de las piezas."""
    presentes = {a['ambito'] for a in arts}
    if any(BARRIOS.search(a['titulo'] + ' ' + a['extracto']) for a in arts):
        return 'Sant Andreu'
    return next(x for x in ('Sant Andreu', 'Barcelona', 'Catalunya', 'España') if x in presentes)


def elegir_portada(noticias):
    """Tres aperturas de temas distintos, con una de economía o tecnología."""
    fijas = ('Economía', 'Tecnología')
    elegidas = []

    def distinta(n):
        ps = set(palabras(n['titulo']))
        return all(len(ps & set(palabras(e['titulo']))) < 3 for e in elegidas)
    orden = [n for n in noticias if n['categoria'] != 'Noticias positivas']
    for n in orden:
        if len(elegidas) == 3:
            break
        if distinta(n):
            elegidas.append(n)
    if len(elegidas) == 3 and not any(n['categoria'] in fijas for n in elegidas):
        ultima = elegidas.pop()
        elegidas.append(next((n for n in orden if n['categoria'] in fijas and n['medios'] >= 2 and distinta(n)), ultima))
    for i, n in enumerate(elegidas, 1):
        n['portada'], n['posicion_portada'] = True, i


def seleccionar(historias, maximo, por_medio=MAX_SUELTAS_MEDIO):
    """Las más relevantes, sin titulares gancho ni un medio que cope la sección."""
    elegidas, sueltas = [], Counter()
    for h in sorted(historias, key=orden_relevancia):
        if h['medios'] == 1:
            medio = h['fuentes'][0]['medio']
            if CEBO.search(h['titulo']) or sueltas[medio] >= por_medio:
                continue
            sueltas[medio] += 1
        elegidas.append(h)
        if len(elegidas) == maximo:
            break
    return elegidas


def orden_relevancia(h):
    return -h['relevancia'], h['id']


def toca_edicion(anterior, ahora):
    """Una edición al día. Durante la noche cada ejecución la mejora, y a HORA_LISTA queda
    fija; si a esa hora aún no hay edición de hoy, la hace la siguiente ejecución."""
    if not anterior:
        return True
    hora = ahora.astimezone(MADRID).hour
    de_noche = hora >= 24 + HORA_LISTA - MARGEN or hora < HORA_LISTA
    return de_noche or anterior['fecha_edicion'] < dia_edicion(ahora)


def dia_edicion(ahora):
    """La mañana para la que se prepara: por la noche ya es la del día siguiente."""
    return (ahora.astimezone(MADRID) + timedelta(hours=MARGEN - HORA_LISTA)).date().isoformat()


def reciente(grupo, ahora):
    plazo = max(HORAS_EDICION if caduca(a) == HORAS_NORMAL else caduca(a) for a in grupo)
    return min(edad(a, ahora) for a in grupo) <= plazo


def edicion(articulos, ahora, ids_previos=None):
    ids_previos = ids_previos or {}
    mundo, local, usados = defaultdict(list), defaultdict(list), set()
    for grupo in agrupar(articulos):
        if not reciente(grupo, ahora):
            continue
        h, zona = historia(grupo, ahora)
        # Conserva el id aunque entren o caduquen artículos: guardar una noticia depende de ello.
        previos = Counter(ids_previos[a['url']] for a in grupo if a['url'] in ids_previos)
        for candidato, _ in previos.most_common():
            if candidato not in usados:
                h['id'] = candidato
                break
        usados.add(h['id'])
        for a in grupo:
            a['grupo'] = h['id']
        if zona:
            h.update(categoria='Local', ambito_local=zona)
            local[zona].append(h)
        else:
            mundo[h['categoria']].append(h)
    noticias = []
    for c, hs in mundo.items():
        pocas_fuentes = c in ('Noticias positivas', 'Ciencia', 'Medioambiente')
        noticias += seleccionar(hs, MAX_CATEGORIA.get(c, MAX_NORMAL), 10 if pocas_fuentes else MAX_SUELTAS_MEDIO)
    noticias.sort(key=orden_relevancia)
    elegir_portada(noticias)
    locales = [h for zona, hs in local.items()
               for h in seleccionar(hs, MAX_AMBITO, 10 if zona == 'Sant Andreu' else 6)]
    return {
        'schema_version': 1, 'tipo': 'real', 'automatica': True,
        'edicion_id': ahora.strftime('%Y%m%dT%H%M'), 'titulo': 'Perspectiva · edición automática',
        'fecha_edicion': dia_edicion(ahora),
        'actualizado_en': ahora.isoformat(timespec='seconds').replace('+00:00', 'Z'),
        'noticias': noticias, 'noticias_locales': locales,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--salida', required=True, type=Path)
    ap.add_argument('--anterior', type=Path)
    ap.add_argument('--forzar', action='store_true', help='hacer la edición ahora, sin esperar a la hora')
    op = ap.parse_args()
    ahora = datetime.now(timezone.utc)
    fuentes = json.loads((AQUI / 'fuentes.json').read_text('utf-8'))
    def leer(nombre_archivo):
        archivo = op.anterior / nombre_archivo if op.anterior else None
        return json.loads(archivo.read_text('utf-8')) if archivo and archivo.exists() else None
    previos, ed = leer('articulos.json') or [], leer('noticias.json')
    ids_previos = {a['url']: a['grupo'] for a in previos if a.get('grupo')}

    fondo, estado = {a['url']: a for a in previos}, []
    with ThreadPoolExecutor(16) as ex:
        for fuente, arts, error in ex.map(lambda f: descargar(f, ahora), fuentes):
            vivos = [a for a in arts if edad(a, ahora) <= caduca(a)]
            for a in vivos:
                viejo = fondo.get(a['url'])
                # Si está en dos secciones, manda la específica sobre «Mundo».
                if viejo and viejo['categoria'] not in ('Mundo', 'Local'):
                    a = {**a, 'categoria': viejo['categoria'], 'ambito': viejo['ambito']}
                if a['url'] in ids_previos:
                    a['grupo'] = ids_previos[a['url']]
                fondo[a['url']] = a
            estado.append({'medio': fuente['medio'], 'url': fuente['url'], 'recibidos': len(arts),
                           'recientes': len(vivos), 'error': error})
    articulos = [a for a in fondo.values() if edad(a, ahora) <= caduca(a)]
    funcionan = {e['medio'] for e in estado if e['recibidos']}
    nueva = op.forzar or toca_edicion(ed, ahora)
    if nueva:
        ed = edicion(articulos, ahora, ids_previos)
        ed['resumen'] = {'medios': len(funcionan), 'articulos': len(articulos),
                         'fuentes_caidas': sorted({e['medio'] for e in estado} - funcionan)}

    for e in estado:
        print(f"{'OK ' if e['recibidos'] else 'MAL'} {e['recientes']:4}/{e['recibidos']:<4} {e['medio']}  {e['url']}  {e['error'] or ''}")
    print('Edición nueva' if nueva else f"Se mantiene la edición del {ed['fecha_edicion']}",
          json.dumps(ed['resumen'], ensure_ascii=False), f'{len(articulos)} artículos guardados')
    # Ante un fallo general de red es mejor conservar la edición anterior.
    if len(funcionan) < len({f['medio'] for f in fuentes}) / 3:
        sys.exit('Responden muy pocas fuentes: no se publica esta edición.')
    op.salida.mkdir(parents=True, exist_ok=True)
    for nombre_archivo, datos in (('noticias.json', ed), ('articulos.json', articulos), ('estado.json', estado)):
        (op.salida / nombre_archivo).write_text(json.dumps(datos, ensure_ascii=False, separators=(',', ':')), 'utf-8')


if __name__ == '__main__':
    main()
