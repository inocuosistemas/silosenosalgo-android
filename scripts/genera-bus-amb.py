#!/usr/bin/env python3
"""
Los autobuses del AMB que llegan a las estaciones de Rodalies de la zona, para
la pestaña Trenes (ir a la estación en bus): `public/datos/bus-amb.json`.

Sale del GTFS abierto del AMB (https://www.ambmobilitat.cat/OpenData/google_transit.zip)
o, si no contesta, de la parte del AMB del GTFS conjunto de la ATM (ver `ATM`),
pero solo lo que hace falta: las líneas que paran a menos de 200 m de alguna de
las estaciones de `ESTACIONES` y las de `LINEAS_SIEMPRE`, sus paradas, y las
salidas de las próximas tres semanas. La red entera son ~900.000 pasos; esto, unos cientos de KB.

Uso:  python3 scripts/genera-bus-amb.py [google_transit.zip]
Se rehace cada semana o dos (los servicios del AMB van casi por fecha).
"""
import csv, io, json, math, os, sys, urllib.request, zipfile, datetime, collections

# Las estaciones de Rodalies donde se mira: código de Adif, lat, lon. De
# momento, la de Viladecans; se añaden aquí.
ESTACIONES = {'71709': (41.3095086, 2.02741857)}
CERCA_M = 200
# Y las líneas que se cargan siempre, pasen o no junto a una estación (para un
# tramo de bus entre dos paradas cualesquiera). Se añaden aquí por su nombre.
LINEAS_SIEMPRE = {'L97'}
DIAS = 21
SALIDA = os.environ.get('SALIDA', 'public/datos/bus-amb.json')

AMB = 'https://www.ambmobilitat.cat/OpenData/google_transit.zip'
# EL PLAN B (9/12/2026): desde el 7/12 el AMB contesta 401 a su zip (sin pedir
# credenciales ni avisar en su catálogo, que lo sigue dando como libre). El
# GTFS conjunto de la ATM («Autobusos i trens de Catalunya», datos abiertos de
# libre uso citando la fuente) lleva las mismas líneas del AMB, con los mismos
# códigos precedidos de «AMB_». Se baja de la copia de Mobility Database
# (mdb-2826), que lo renueva a diario. Pesa ~95 MB (la red entera de Cataluña).
ATM = 'https://files.mobilitydatabase.org/mdb-2826/latest.zip'
PREFIJO = 'AMB_'
# Las columnas con un código que en la ATM lleva el prefijo.
CODIGOS = ('agency_id', 'route_id', 'trip_id', 'stop_id', 'service_id', 'shape_id', 'parent_station')
# Y de cada fichero, la columna que dice si la fila es del AMB.
DE_QUIEN = {'routes.txt': 'route_id', 'trips.txt': 'trip_id', 'stop_times.txt': 'trip_id', 'stops.txt': 'stop_id',
            'calendar.txt': 'service_id', 'calendar_dates.txt': 'service_id'}


def dist(a, b, c, d):
    r = math.pi / 180
    x = math.sin((c - a) * r / 2) ** 2 + math.cos(a * r) * math.cos(c * r) * math.sin((d - b) * r / 2) ** 2
    return 6371000 * 2 * math.atan2(math.sqrt(x), math.sqrt(1 - x))


def lee(z, nombre):
    return csv.DictReader(io.TextIOWrapper(z.open(nombre), encoding='utf-8-sig'))


def segundos(h):
    p = [int(x) for x in h.split(':')]
    return p[0] * 3600 + p[1] * 60 + (p[2] if len(p) > 2 else 0)


def solo_amb(atm):
    """Del GTFS de la ATM, un zip con lo del AMB y sus códigos sin el prefijo: como el del AMB."""
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, 'w', zipfile.ZIP_DEFLATED) as z:
        for nombre, columna in DE_QUIEN.items():
            filas = lee(atm, nombre)
            texto = io.StringIO()
            w = csv.DictWriter(texto, fieldnames=filas.fieldnames, lineterminator='\n')
            w.writeheader()
            for r in filas:
                if not r[columna].startswith(PREFIJO):
                    continue
                for c in CODIGOS:
                    if r.get(c, '').startswith(PREFIJO):
                        r[c] = r[c][len(PREFIJO):]
                w.writerow(r)
            z.writestr(nombre, texto.getvalue())
    return zipfile.ZipFile(salida)


def descarga():
    """El zip del AMB o, si no contesta, lo del AMB del de la ATM (ver `ATM`)."""
    try:
        return zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(AMB, timeout=120).read()))
    except Exception as e:  # noqa: BLE001
        print(f'El GTFS del AMB no contesta ({e}): se usa el de la ATM.', file=sys.stderr)
    return solo_amb(zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(ATM, timeout=300).read())))


def main():
    if len(sys.argv) > 1:
        z = zipfile.ZipFile(sys.argv[1])
        # Uno de la ATM (sus códigos llevan el prefijo): solo lo del AMB.
        if any(r['route_id'].startswith(PREFIJO) for r in lee(z, 'routes.txt')):
            z = solo_amb(z)
    else:
        z = descarga()

    paradas = {r['stop_id']: r for r in lee(z, 'stops.txt')}
    lineas = {r['route_id']: r for r in lee(z, 'routes.txt')}
    viajes = {r['trip_id']: r for r in lee(z, 'trips.txt')}

    # Las paradas de cada estación.
    de_estacion = {}
    for sid, p in paradas.items():
        for est, (la, lo) in ESTACIONES.items():
            if dist(la, lo, float(p['stop_lat']), float(p['stop_lon'])) <= CERCA_M:
                de_estacion[sid] = est

    # Los pasos de cada viaje, y qué viajes tocan una estación.
    pasos = collections.defaultdict(list)
    for r in lee(z, 'stop_times.txt'):
        pasos[r['trip_id']].append((int(r['stop_sequence']), r['stop_id'], segundos(r['departure_time'] or r['arrival_time'])))
    rutas = {viajes[t]['route_id'] for t, v in pasos.items() if t in viajes and any(s in de_estacion for _, s, _ in v)}
    rutas |= {rid for rid, l in lineas.items() if l['route_short_name'] in LINEAS_SIEMPRE}

    # Los días de servicio, desde hoy.
    hoy = datetime.date.today()
    dias = [hoy + datetime.timedelta(days=i) for i in range(DIAS)]
    nombres_dia = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
    calendario = {r['service_id']: r for r in lee(z, 'calendar.txt')}
    excepciones = collections.defaultdict(dict)
    for r in lee(z, 'calendar_dates.txt'):
        excepciones[r['service_id']][r['date']] = r['exception_type']

    def activo(servicio, d):
        k = d.strftime('%Y%m%d')
        e = excepciones[servicio].get(k)
        if e == '1':
            return True
        if e == '2':
            return False
        c = calendario.get(servicio)
        return bool(c) and c[nombres_dia[d.weekday()]] == '1' and c['start_date'] <= k <= c['end_date']

    # Lo que se guarda: paradas usadas, líneas, servicios con sus días, y
    # viajes como [línea, servicio, destino, [[parada, segundos], …], trip_id].
    # El trip_id, para su hora de paso de ahora (el tiempo real del AMB, ver
    # functions/lib/ambEnVivo.ts): las versiones de antes de la web lo ignoran.
    usadas, lista_paradas, idx_parada = set(), [], {}
    lista_lineas, idx_linea = [], {}
    lista_servicios, idx_servicio = [], {}
    salida_viajes = []
    for tid, v in pasos.items():
        t = viajes.get(tid)
        if not t or t['route_id'] not in rutas:
            continue
        dias_activo = [i for i, d in enumerate(dias) if activo(t['service_id'], d)]
        if not dias_activo:
            continue
        v.sort()
        for _, s, _ in v:
            if s not in idx_parada:
                p = paradas[s]
                idx_parada[s] = len(lista_paradas)
                lista_paradas.append({
                    'id': s, 'nombre': p['stop_name'],
                    'lat': round(float(p['stop_lat']), 6), 'lon': round(float(p['stop_lon']), 6),
                    **({'estacion': de_estacion[s]} if s in de_estacion else {}),
                })
        r = lineas[t['route_id']]
        if t['route_id'] not in idx_linea:
            idx_linea[t['route_id']] = len(lista_lineas)
            lista_lineas.append({'nombre': r['route_short_name'], 'color': '#' + (r.get('route_color') or 'ffaa00')})
        if t['service_id'] not in idx_servicio:
            idx_servicio[t['service_id']] = len(lista_servicios)
            lista_servicios.append(dias_activo)
        salida_viajes.append([idx_linea[t['route_id']], idx_servicio[t['service_id']], t.get('trip_headsign', ''),
                              [[idx_parada[s], seg] for _, s, seg in v], tid])

    salida = {
        'generado': hoy.isoformat(),
        # Cuándo se generó, con hora (UTC): la web dice «actualizado el 5/10 a las 03:12».
        'generadoEn': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z'),
        'desde': dias[0].isoformat(),
        'estaciones': list(ESTACIONES.keys()),
        'paradas': lista_paradas,
        'lineas': lista_lineas,
        # Por servicio, los días (desde `desde`, 0 = ese día) en que circula.
        'servicios': lista_servicios,
        'viajes': salida_viajes,
    }
    with open(SALIDA, 'w', encoding='utf-8') as f:
        json.dump(salida, f, ensure_ascii=False, separators=(',', ':'))
    print(f"{SALIDA}: {len(lista_lineas)} líneas ({', '.join(sorted(l['nombre'] for l in lista_lineas))}), "
          f"{len(lista_paradas)} paradas, {len(salida_viajes)} viajes")

    # Y del mismo zip, la red entera para el tiempo real del AMB, junto a este
    # fichero (ver genera-amb-red.py): así la tarea semanal la renueva sin otro
    # paso. Si falla, el horario ya está guardado.
    try:
        import importlib.util
        ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'genera-amb-red.py')
        spec = importlib.util.spec_from_file_location('genera_amb_red', ruta)
        red = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(red)
        red.genera(z, os.path.join(os.path.dirname(SALIDA) or '.', 'amb-red.json'))
    except Exception as e:  # noqa: BLE001
        print(f'amb-red.json: no se ha podido generar ({e})', file=sys.stderr)


if __name__ == '__main__':
    main()
