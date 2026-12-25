#!/usr/bin/env python3
"""Imprime una edición en texto para revisarla a simple vista."""
import json, sys
from collections import Counter

ed = json.load(open(sys.argv[1], encoding='utf-8'))
for nombre in ('noticias', 'noticias_locales'):
    ns = ed[nombre]
    print(f'\n##### {nombre}: {len(ns)}', dict(Counter(n.get('ambito_local') or n['categoria'] for n in ns)))
    print('Con 2 medios o más:', sum(n['medios'] > 1 for n in ns), '· con 3 o más:', sum(n['medios'] > 2 for n in ns))
    for n in ns:
        marca = '*' if n['portada'] else ' '
        print(f"{marca}[{n['medios']}] {n.get('ambito_local') or n['categoria']} | {n['titulo']}")
        if n['medios'] > 1:
            for f in n['fuentes']:
                print(f"        - {f['medio']}: {f['titular']}")
