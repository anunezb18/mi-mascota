"""Localidades de Bogotá con un punto de referencia aproximado de cada una.

Sirven para ubicar una cuenta nueva cuando solo se conoce su localidad: el
punto alimenta el criterio de cercanía de las recomendaciones y el atajo
«Usar la sede» del formulario de mascotas. Son los mismos puntos que usa el
frontend (src/lib/bogota.ts).
"""

from typing import Any

from app.shared.texto import sin_tildes

# nombre oficial -> (longitud, latitud)
LOCALIDADES: dict[str, tuple[float, float]] = {
    "Usaquén": (-74.0307, 4.6949),
    "Chapinero": (-74.0628, 4.6486),
    "Santa Fe": (-74.0705, 4.6097),
    "San Cristóbal": (-74.0838, 4.5724),
    "Usme": (-74.1263, 4.4795),
    "Tunjuelito": (-74.1323, 4.5747),
    "Bosa": (-74.1903, 4.6184),
    "Kennedy": (-74.1469, 4.628),
    "Fontibón": (-74.141, 4.678),
    "Engativá": (-74.111, 4.707),
    "Suba": (-74.0836, 4.7417),
    "Barrios Unidos": (-74.0738, 4.6672),
    "Teusaquillo": (-74.079, 4.6375),
    "Los Mártires": (-74.0905, 4.6047),
    "Puente Aranda": (-74.1153, 4.6146),
    "La Candelaria": (-74.0727, 4.5967),
    "Rafael Uribe Uribe": (-74.1157, 4.5747),
    "Ciudad Bolívar": (-74.1548, 4.5089),
}

_POR_CLAVE = {sin_tildes(nombre).lower(): nombre for nombre in LOCALIDADES}


def nombre_localidad(texto: str | None) -> str | None:
    """Nombre oficial de la localidad, sin importar tildes ni mayúsculas; None si no es de Bogotá."""
    if not texto:
        return None
    return _POR_CLAVE.get(sin_tildes(texto.strip()).lower())


def punto_localidad(texto: str | None) -> dict[str, Any] | None:
    """Punto GeoJSON de referencia de la localidad, o None si no se reconoce."""
    nombre = nombre_localidad(texto)
    if nombre is None:
        return None
    lng, lat = LOCALIDADES[nombre]
    return {"type": "Point", "coordinates": [lng, lat]}
