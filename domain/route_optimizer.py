import json
import math
import re
import urllib.parse
import urllib.request
from typing import List, Optional, Tuple
from domain.models import Cliente


def parse_coords_from_text(raw: str) -> Optional[Tuple[float, float]]:
    """Extrae (latitud, longitud) desde URLs de Google Maps / WhatsApp o texto plano."""
    txt = urllib.parse.unquote((raw or "").strip())
    if not txt:
        return None
    patterns = [
        r"[?&](?:q|query|ll|center)=(-?\d{1,2}\.\d{3,}),\s*(-?\d{1,3}\.\d{3,})",
        r"@(-?\d{1,2}\.\d{3,}),\s*(-?\d{1,3}\.\d{3,})",
        r"(-?\d{1,2}\.\d{3,})\s*,\s*(-?\d{1,3}\.\d{3,})",
    ]
    for pat in patterns:
        m = re.search(pat, txt)
        if m:
            try:
                lat = float(m.group(1))
                lon = float(m.group(2))
                if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0 and not (lat == 0.0 and lon == 0.0):
                    return (lat, lon)
            except ValueError:
                pass
    return None


def build_full_address(ubicacion: str, default_zone: str = "Centenario, Neuquén, Argentina") -> str:
    """Completa localidad/provincia/país si la dirección solo tiene calle y altura."""
    addr = " ".join((ubicacion or "").strip().split())
    if not addr:
        return ""
    low = addr.lower()
    known_zones = ("centenario", "neuquen", "neuquén", "plottier", "cipolletti", "vista alegre", "argentina")
    if any(z in low for z in known_zones):
        if "argentina" not in low:
            return f"{addr}, Argentina"
        return addr
    return f"{addr}, {default_zone}"


def geocode_address_nominatim(address: str, timeout: float = 4.0) -> Optional[Tuple[float, float]]:
    """Resuelve (latitud, longitud) vía OpenStreetMap Nominatim para optimizar recorridos."""
    full = build_full_address(address)
    if not full:
        return None
    q = urllib.parse.quote(full)
    url = f"https://nominatim.openstreetmap.org/search?format=json&limit=1&countrycodes=ar&q={q}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PreventistaApp/2.1"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, list) and data:
            return (float(data[0]["lat"]), float(data[0]["lon"]))
    except Exception:
        return None
    return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distancia geodésica aproximada en kilómetros entre dos coordenadas."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * (math.sin(dl / 2.0) ** 2)
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _cliente_coords(c: Cliente) -> Optional[Tuple[float, float]]:
    if c.latitud is not None and c.longitud is not None:
        return (float(c.latitud), float(c.longitud))
    if c.mapa_url:
        coords = parse_coords_from_text(c.mapa_url)
        if coords:
            return coords
    if c.ubicacion:
        return parse_coords_from_text(c.ubicacion)
    return None


def _path_distance_km(ordered: List[Cliente], origen_coords: Optional[Tuple[float, float]]) -> float:
    if not ordered:
        return 0.0
    total = 0.0
    prev = origen_coords
    for c in ordered:
        coords = _cliente_coords(c)
        if coords is None:
            continue
        if prev is not None:
            total += haversine_km(prev[0], prev[1], coords[0], coords[1])
        prev = coords
    return total


def optimizar_recorrido_2opt(
    clientes: List[Cliente],
    origen_coords: Optional[Tuple[float, float]] = None,
) -> Tuple[List[Cliente], List[Cliente], float]:
    """
    Ordena los clientes con coordenadas usando Nearest Neighbor + 2-opt para minimizar
    la distancia total del recorrido. Retorna (ordenados_con_coords, sin_coords, km_totales).
    """
    con_coords: List[Cliente] = []
    sin_coords: List[Cliente] = []
    for c in clientes:
        if _cliente_coords(c) is not None:
            con_coords.append(c)
        else:
            sin_coords.append(c)

    if len(con_coords) <= 2:
        return con_coords, sin_coords, round(_path_distance_km(con_coords, origen_coords), 2)

    # 1. Construcción inicial: Vecino más cercano
    remaining = list(con_coords)
    route: List[Cliente] = []
    curr_pos = origen_coords
    if curr_pos is None:
        first = remaining.pop(0)
        route.append(first)
        curr_pos = _cliente_coords(first)

    while remaining:
        best_idx = 0
        best_dist = float("inf")
        for idx, cand in enumerate(remaining):
            coords = _cliente_coords(cand)
            d = haversine_km(curr_pos[0], curr_pos[1], coords[0], coords[1])
            if d < best_dist:
                best_dist = d
                best_idx = idx
        nxt = remaining.pop(best_idx)
        route.append(nxt)
        curr_pos = _cliente_coords(nxt)

    # 2. Mejora iterativa 2-opt (elimina cruces en el camino)
    n = len(route)
    best_dist = _path_distance_km(route, origen_coords)
    improved = True
    iters = 0
    while improved and iters < 80:
        improved = False
        iters += 1
        start_i = 0 if origen_coords is not None else 1
        for i in range(start_i, n - 1):
            for k in range(i + 1, n):
                candidate = route[:i] + list(reversed(route[i:k + 1])) + route[k + 1:]
                d = _path_distance_km(candidate, origen_coords)
                if d + 1e-6 < best_dist:
                    route = candidate
                    best_dist = d
                    improved = True
                    break
            if improved:
                break

    return route, sin_coords, round(best_dist, 2)


def _cliente_map_stop(c: Cliente) -> str:
    coords = _cliente_coords(c)
    if coords is not None:
        return f"{coords[0]},{coords[1]}"
    return build_full_address(c.ubicacion or "")


def build_google_maps_multi_stop_url(clientes: List[Cliente], chunk_size: int = 9) -> List[Tuple[str, str]]:
    """
    Genera links de Google Maps con múltiples paradas (hasta 9 paradas por tramo para app móvil).
    """
    valid: List[Tuple[Cliente, str]] = []
    for c in clientes:
        stop = _cliente_map_stop(c)
        if stop:
            valid.append((c, stop))

    if not valid:
        return []

    tramos: List[Tuple[str, str]] = []
    for start in range(0, len(valid), chunk_size):
        slice_items = valid[start:start + chunk_size]
        stops = [s for _, s in slice_items]
        destination = stops[-1]
        waypoints = stops[:-1]
        if waypoints:
            wp_str = urllib.parse.quote("|".join(waypoints), safe=",|")
            dest_str = urllib.parse.quote(destination, safe=",")
            url = (
                f"https://www.google.com/maps/dir/?api=1&travelmode=driving"
                f"&waypoints={wp_str}&destination={dest_str}"
            )
        else:
            dest_str = urllib.parse.quote(destination, safe=",")
            url = f"https://www.google.com/maps/dir/?api=1&travelmode=driving&destination={dest_str}"

        idx_ini = start + 1
        idx_fin = start + len(slice_items)
        label = (
            f"Paradas {idx_ini} a {idx_fin} ({slice_items[0][0].nombre_comercio} -> {slice_items[-1][0].nombre_comercio})"
            if len(valid) > chunk_size
            else f"Abrir ruta completa ({len(slice_items)} paradas)"
        )
        tramos.append((label, url))

    return tramos
