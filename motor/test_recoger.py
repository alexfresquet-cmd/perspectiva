import json
import unittest
from datetime import datetime, timedelta, timezone

import recoger as r

AHORA = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


def art(titulo, medio, categoria='Mundo', horas=1, pais='España', **extra):
    url = f"https://{medio.lower().replace(' ', '')}.example/{abs(hash(titulo))}"
    return {'url': url, 'titulo': titulo, 'extracto': '', 'medio': medio, 'pais': pais, 'categoria': categoria,
            'ambito': None, 'idioma': 'es', 'publicado': (AHORA - timedelta(hours=horas)).isoformat(), **extra}


BCE = [art('El BCE baja los tipos de interés al 1,75% por la debilidad de la eurozona', 'Uno', 'Economía', 3),
       art('El BCE recorta los tipos de interés hasta el 1,75%', 'Dos', 'Economía', 2, 'Alemania'),
       art('Lagarde anuncia que el BCE baja los tipos de interés un cuarto de punto', 'Tres', 'Economía', 1)]
OTRAS = [art('Un terremoto de magnitud 6 sacude el norte de Chile', 'Uno'),
         art('La NASA retrasa el lanzamiento de su sonda a Venus', 'Dos', 'Ciencia'),
         art('Protestas multitudinarias en Belgrado contra el Gobierno serbio', 'Tres')]
# Relleno sin relación: el peso de cada palabra depende de lo rara que sea en el conjunto.
OTRAS += [art(f'Suceso{i}abc ocurrido{i}xyz lugar{i}qwe persona{i}rty', 'Cuatro', horas=30) for i in range(60)]


class Lectura(unittest.TestCase):
    FUENTE = {'medio': 'X', 'pais': 'España', 'categoria': 'Economía', 'url': 'https://x.example'}

    def leer(self, items):
        return r.leer_feed(f'<rss><channel>{items}</channel></rss>'.encode(), self.FUENTE, AHORA)

    def item(self, url, titulo='Un titular suficientemente largo', fecha='Fri, 25 Dec 2026 10:00:00 GMT'):
        return f'<item><title>{titulo}</title><link>{url}</link><pubDate>{fecha}</pubDate><description>&lt;p&gt;Hola&lt;/p&gt;</description></item>'

    def test_lee_y_limpia(self):
        a, = self.leer(self.item('https://x.example/eco/a?utm_source=rss'))
        self.assertEqual((a['url'], a['extracto']), ('https://x.example/eco/a', 'Hola'))

    def test_descarta_deportes_sin_fecha_y_enlaces_no_web(self):
        self.assertEqual(self.leer(self.item('https://x.example/deportes/a') + self.item('javascript:alert(1)')
                                   + self.item('https://x.example/b', fecha='')), [])

    def test_seccion_tecnologica_de_un_diario_economico(self):
        self.assertEqual(self.leer(self.item('https://x.example/smartlife/a'))[0]['categoria'], 'Tecnología')

    def test_el_cine_de_una_web_de_tecnologia_es_cultura(self):
        fuente = {**self.FUENTE, 'categoria': 'Tecnología'}
        xml = f"<rss>{self.item('https://x.example/a', 'La nueva serie de HBO recupera la magia')}</rss>".encode()
        self.assertEqual(r.leer_feed(xml, fuente, AHORA)[0]['categoria'], 'Cultura')

    def test_fecha_futura_se_limita_a_ahora(self):
        a, = self.leer(self.item('https://x.example/a', fecha='Sat, 26 Dec 2026 10:00:00 GMT'))
        self.assertEqual(datetime.fromisoformat(a['publicado']), AHORA)

    def test_atom(self):
        x = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Un titular suficientemente largo</title><link rel="alternate" href="https://x.example/a"/><updated>2026-12-25T10:00:00Z</updated></entry></feed>'
        self.assertEqual(len(r.leer_feed(x, self.FUENTE, AHORA)), 1)


class Agrupacion(unittest.TestCase):
    def test_une_el_mismo_hecho_y_no_los_demas(self):
        tam = sorted(len(g) for g in r.agrupar(BCE + OTRAS))
        self.assertEqual(tam, [1] * len(OTRAS) + [3])

    def test_un_medio_cuenta_una_vez(self):
        h, _ = r.historia([BCE[0], {**BCE[1], 'medio': 'Uno'}], AHORA)
        self.assertEqual(h['medios'], 1)


class Edicion(unittest.TestCase):
    def test_manda_lo_que_cubren_mas_medios(self):
        ed = r.edicion(BCE + OTRAS, AHORA)
        self.assertEqual((ed['noticias'][0]['medios'], ed['noticias'][0]['categoria']), (3, 'Economía'))
        self.assertTrue(ed['noticias'][0]['portada'])

    def test_id_estable_cuando_caduca_el_primer_articulo(self):
        arts = [dict(a) for a in BCE + OTRAS]
        antes = r.edicion(arts, AHORA)['noticias'][0]['id']
        previos = {a['url']: a['grupo'] for a in arts if 'grupo' in a}
        self.assertEqual(r.edicion(arts[1:], AHORA, previos)['noticias'][0]['id'], antes)

    def test_sant_andreu_no_es_sant_andreu_de_la_barca(self):
        local = dict(categoria='Local', ambito='Barcelona')
        a = art("Obras en la Sagrera y Sant Andreu durante enero", 'Uno', **{'categoria': 'Local'})
        b = art('Incendio en una nave de Sant Andreu de la Barca', 'Dos', **{'categoria': 'Local'})
        for x in (a, b):
            x.update(local)
        zonas = {n['titulo'][:5]: n['ambito_local'] for n in r.edicion([a, b], AHORA)['noticias_locales']}
        self.assertEqual(zonas, {'Obras': 'Sant Andreu', 'Incen': 'Barcelona'})


class UnaAlDia(unittest.TestCase):
    AYER = {'fecha_edicion': '2026-12-25'}

    def toca(self, hora_utc, anterior=AYER, dia=(2026, 12, 26)):
        return r.toca_edicion(anterior, datetime(*dia, hora_utc, 17, tzinfo=timezone.utc))

    def test_se_prepara_de_noche_y_queda_fija_de_dia(self):
        hoy = {'fecha_edicion': '2026-12-26'}
        self.assertTrue(self.toca(0, hoy))                                  # 1:17 en Madrid: la mejora
        self.assertTrue(self.toca(4, hoy))                                  # 5:17
        self.assertFalse(self.toca(5, hoy))                                 # 6:17: ya no cambia
        self.assertFalse(self.toca(18, hoy))                                # 19:17
        self.assertTrue(self.toca(19, hoy))                                 # 20:17: empieza la de mañana
        self.assertTrue(self.toca(7))                                       # si no hubo ninguna, la siguiente vale
        self.assertTrue(self.toca(12, None))                                # primera vez

    def test_lleva_la_fecha_de_la_manana_en_que_se_lee(self):
        def dia(*t):
            return r.dia_edicion(datetime(*t, tzinfo=timezone.utc))
        self.assertEqual(dia(2026, 12, 26, 18, 17), '2026-12-26')           # 19:17
        self.assertEqual(dia(2026, 12, 26, 19, 17), '2026-12-27')           # 20:17
        self.assertEqual(dia(2026, 12, 27, 4, 17), '2026-12-27')            # 5:17
        self.assertEqual(dia(2027, 6, 30, 18, 17), '2027-07-01')            # 20:17 en verano

    def test_horario_de_verano(self):
        hoy = {'fecha_edicion': '2027-07-01'}
        self.assertTrue(self.toca(3, hoy, (2027, 7, 1)))                    # 5:17
        self.assertFalse(self.toca(4, hoy, (2027, 7, 1)))                   # 6:17
        self.assertTrue(self.toca(18, hoy, (2027, 7, 1)))                   # 20:17

    def test_deja_fuera_lo_de_anteayer_pero_no_un_hecho_que_sigue(self):
        viejo = art('Un volcán entra en erupción en Islandia de madrugada', 'Uno', horas=40)
        sigue = [{**BCE[0], 'publicado': viejo['publicado']}, BCE[1], BCE[2]]
        titulos = [n['titulo'] for n in r.edicion([viejo] + sigue + OTRAS, AHORA)['noticias']]
        self.assertNotIn(viejo['titulo'], titulos)
        self.assertTrue(any('BCE' in t for t in titulos))


class Fuentes(unittest.TestCase):
    def test_lista_valida(self):
        fs = json.loads((r.AQUI / 'fuentes.json').read_text('utf-8'))
        self.assertEqual(len(fs), len({f['url'] for f in fs}))
        for f in fs:
            self.assertTrue(f['medio'] and f['pais'] and f['url'].startswith('http'))
            self.assertEqual(f['categoria'] == 'Local', 'ambito' in f, f)


if __name__ == '__main__':
    unittest.main()
