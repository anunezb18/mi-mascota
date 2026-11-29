import logging
import re
from datetime import timedelta
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import UploadFile
from gridfs.errors import NoFile
from pymongo import ReturnDocument

from app.core.errors import error
from app.db.mongo import BUCKET_FOTOS, MASCOTAS, SOLICITUDES, bucket_fotos, col
from app.shared.serializacion import a_json, ahora, oid, sin_nulos
from app.shared.texto import regex_flexible
from app.shared.tipos import ETAPA_RANGO_MESES

from .schemas import MascotaIn, MascotaUpdate, RegistroMedicoIn, validar_atributos

TIPOS_IMAGEN = {"image/jpeg", "image/png", "image/webp"}

# Las mascotas de una fundación cuya cuenta desactivó el administrador no se muestran ni reciben solicitudes.
# Se usa $ne en lugar de true para que un documento sin el campo siga siendo visible.
DE_FUNDACION_ACTIVA: dict[str, Any] = {"fundacion.activa": {"$ne": False}}
TAMANO_MAXIMO_FOTO = 8 * 1024 * 1024
# URL que devuelve la subida de una foto: .../api/fotos/<ObjectId de GridFS>
_URL_FOTO = re.compile(r"/fotos/([0-9a-f]{24})(?:[?#].*)?$")

log = logging.getLogger(__name__)


def construir_filtro(
    *,
    especie: str | None = None,
    tamano: str | None = None,
    etapa: str | None = None,
    temperamento: list[str] | None = None,
    estado: str | None = None,
    q: str | None = None,
    incluir_adoptadas: bool = False,
    solo_fundaciones_activas: bool = True,
) -> dict[str, Any]:
    filtro: dict[str, Any] = dict(DE_FUNDACION_ACTIVA) if solo_fundaciones_activas else {}
    if estado:
        filtro["estado"] = estado
    elif not incluir_adoptadas:
        # El catálogo público no muestra las mascotas ya adoptadas
        filtro["estado"] = {"$ne": "adoptada"}
    if especie:
        filtro["especie"] = especie
    if tamano:
        filtro["tamano"] = tamano
    if etapa:
        minimo, maximo = ETAPA_RANGO_MESES[etapa]
        filtro["edad_meses"] = {"$gte": minimo, **({"$lt": maximo} if maximo else {})}
    if temperamento:
        # Debe tener TODOS los rasgos elegidos
        filtro["temperamento"] = {"$all": temperamento}
    if q and q.strip():
        patron = {"$regex": regex_flexible(q), "$options": "i"}
        filtro["$or"] = [{"nombre": patron}, {"raza": patron}]
    return filtro


async def listar_catalogo(
    filtro: dict[str, Any],
    *,
    lat: float | None,
    lng: float | None,
    radio_km: float,
    limite: int | None,
) -> list[dict[str, Any]]:
    if lat is not None and lng is not None:
        # Búsqueda por cercanía: usa el índice 2dsphere y ordena por distancia
        pipeline: list[dict[str, Any]] = [
            {
                "$geoNear": {
                    "near": {"type": "Point", "coordinates": [lng, lat]},
                    "distanceField": "distancia_km",
                    "distanceMultiplier": 0.001,
                    "maxDistance": radio_km * 1000,
                    "query": filtro,
                    "spherical": True,
                }
            },
            {"$set": {"distancia_km": {"$round": ["$distancia_km", 2]}}},
        ]
        if limite:
            pipeline.append({"$limit": limite})
        cursor = await col(MASCOTAS).aggregate(pipeline)
        return [a_json(m) async for m in cursor]

    cursor = col(MASCOTAS).find(filtro).sort("fecha_publicacion", -1)
    if limite:
        cursor = cursor.limit(limite)
    return [a_json(m) async for m in cursor]


async def obtener(mascota_id: str) -> dict[str, Any]:
    mascota = await col(MASCOTAS).find_one({"_id": oid(mascota_id, "La mascota"), **DE_FUNDACION_ACTIVA})
    if mascota is None:
        error(404, "La mascota no existe o fue retirada de la plataforma.")
    return a_json(mascota)


async def _propia(mascota_id: str, fundacion: dict[str, Any]) -> dict[str, Any]:
    mascota = await col(MASCOTAS).find_one({"_id": oid(mascota_id, "La mascota")})
    if mascota is None:
        error(404, "La mascota no existe.")
    if mascota["fundacion_id"] != fundacion["_id"]:
        error(403, "Esta mascota pertenece a otra fundación.")
    return mascota


def resumen_fundacion(fundacion: dict[str, Any]) -> dict[str, Any]:
    """Patrón de referencia extendida: lo que el catálogo muestra de la fundación sin $lookup."""
    return sin_nulos(
        {
            "_id": fundacion["_id"],
            "nombre": fundacion["nombre"],
            "ciudad": fundacion["ciudad"],
            "localidad": fundacion.get("localidad"),
            "telefono": fundacion.get("telefono"),
            "correo": fundacion.get("correo"),
            # Solo una cuenta activa puede publicar; el administrador lo cambia al desactivarla
            "activa": True,
        }
    )


def _registro(registro: RegistroMedicoIn) -> dict[str, Any]:
    return sin_nulos({"_id": ObjectId(), **registro.model_dump()})


async def crear(fundacion: dict[str, Any], datos: MascotaIn) -> dict[str, Any]:
    fecha = ahora()
    historial = sorted((_registro(r) for r in datos.historial_medico), key=lambda r: r["fecha"], reverse=True)
    mascota = {
        **datos.model_dump(exclude={"historial_medico", "ubicacion"}),
        "ubicacion": datos.ubicacion.model_dump(),
        "estado": "disponible",
        "historial_medico": historial,
        "fundacion_id": fundacion["_id"],
        "fundacion": resumen_fundacion(fundacion),
        "fecha_publicacion": fecha,
        "actualizado_en": fecha,
    }
    mascota["ubicacion"]["coordinates"] = list(mascota["ubicacion"]["coordinates"])
    resultado = await col(MASCOTAS).insert_one(mascota)
    mascota["_id"] = resultado.inserted_id
    return a_json(mascota)


async def actualizar(fundacion: dict[str, Any], mascota_id: str, datos: MascotaUpdate) -> dict[str, Any]:
    actual = await _propia(mascota_id, fundacion)
    cambios = datos.model_dump(exclude_none=True)
    if not cambios:
        return a_json(actual)

    especie = cambios.get("especie", actual["especie"])
    if "especie" in cambios or "atributos_especie" in cambios:
        atributos = cambios.get("atributos_especie")
        if atributos is None:
            error(422, "Al cambiar la especie envíe también sus atributos.")
        cambios["atributos_especie"] = validar_atributos(especie, atributos)
    if "ubicacion" in cambios:
        cambios["ubicacion"]["coordinates"] = list(cambios["ubicacion"]["coordinates"])
    if "temperamento" in cambios:
        cambios["temperamento"] = list(dict.fromkeys(cambios["temperamento"]))
    cambios["actualizado_en"] = ahora()

    mascota = await col(MASCOTAS).find_one_and_update(
        {"_id": actual["_id"]}, {"$set": cambios}, return_document=ReturnDocument.AFTER
    )

    # Mantiene coherentes las copias resumidas guardadas en las solicitudes
    if {"nombre", "especie", "fotos"} & cambios.keys():
        await col(SOLICITUDES).update_many(
            {"mascota_id": mascota["_id"]},
            {"$set": {"mascota": {"nombre": mascota["nombre"], "especie": mascota["especie"], "foto": mascota["fotos"][0]}}},
        )
    # Las fotos que se quitaron se borran de GridFS si ya nadie las usa
    if "fotos" in cambios:
        await eliminar_fotos_sin_uso(set(actual["fotos"]) - set(mascota["fotos"]), fundacion["_id"])
    return a_json(mascota)


async def agregar_registro_medico(fundacion: dict[str, Any], mascota_id: str, datos: RegistroMedicoIn) -> dict[str, Any]:
    actual = await _propia(mascota_id, fundacion)
    mascota = await col(MASCOTAS).find_one_and_update(
        {"_id": actual["_id"]},
        {
            # $push con $sort: el arreglo embebido queda ordenado del más reciente al más antiguo
            "$push": {"historial_medico": {"$each": [_registro(datos)], "$sort": {"fecha": -1}}},
            "$set": {"actualizado_en": ahora()},
        },
        return_document=ReturnDocument.AFTER,
    )
    return a_json(mascota)


async def subir_foto(fundacion: dict[str, Any], archivo: UploadFile) -> ObjectId:
    tipo = archivo.content_type or ""
    if tipo not in TIPOS_IMAGEN:
        error(422, "El archivo debe ser una imagen (JPG, PNG o WebP).")
    contenido = await archivo.read()
    if len(contenido) > TAMANO_MAXIMO_FOTO:
        error(422, "La imagen supera el tamaño máximo de 8 MB.")
    return await bucket_fotos().upload_from_stream(
        archivo.filename or "foto",
        contenido,
        metadata={"content_type": tipo, "fundacion_id": fundacion["_id"], "subida_en": ahora()},
    )


async def leer_foto(foto_id: str) -> tuple[bytes, str]:
    try:
        flujo = await bucket_fotos().open_download_stream(ObjectId(foto_id))
    except (NoFile, InvalidId, TypeError):
        error(404, "La foto no existe.")
    contenido = await flujo.read()
    tipo = (flujo.metadata or {}).get("content_type", "application/octet-stream")
    return contenido, tipo


def id_foto(url: str) -> ObjectId | None:
    """ObjectId de GridFS de una URL de foto subida; None si es una URL externa."""
    coincidencia = _URL_FOTO.search(url)
    return ObjectId(coincidencia.group(1)) if coincidencia else None


async def foto_en_uso(foto_id: ObjectId) -> bool:
    """Una foto está en uso si alguna mascota o alguna copia en una solicitud apunta a ella."""
    patron = {"$regex": f"/fotos/{foto_id}(?:[?#].*)?$"}
    return bool(
        await col(MASCOTAS).count_documents({"fotos": patron}, limit=1)
        or await col(SOLICITUDES).count_documents({"mascota.foto": patron}, limit=1)
    )


async def eliminar_fotos_sin_uso(urls: set[str], fundacion_id: ObjectId) -> int:
    """Borra de GridFS (fotos.files y fotos.chunks) las fotos quitadas que ya no usa nadie.

    Solo borra fotos subidas por la misma fundación. Es un paso posterior a la
    actualización: si falla, la limpieza periódica lo vuelve a intentar.
    """
    borradas = 0
    for url in urls:
        foto_id = id_foto(url)
        if foto_id is None:
            continue
        try:
            archivo = await col(f"{BUCKET_FOTOS}.files").find_one({"_id": foto_id}, {"metadata.fundacion_id": 1})
            if archivo is None or (archivo.get("metadata") or {}).get("fundacion_id") != fundacion_id:
                continue
            if not await foto_en_uso(foto_id):
                await bucket_fotos().delete(foto_id)
                borradas += 1
        except Exception:  # noqa: BLE001 - la limpieza nunca debe romper la edición
            log.exception("No fue posible borrar la foto %s de GridFS", foto_id)
    return borradas


async def limpiar_fotos_huerfanas(antiguedad: timedelta = timedelta(hours=24)) -> int:
    """Borra las fotos de GridFS que ninguna mascota ni solicitud usa.

    Cubre las fotos que se subieron pero nunca se guardaron (formulario
    abandonado). La antigüedad mínima evita borrar una foto recién subida cuyo
    formulario todavía no se ha enviado.
    """
    limite = ahora() - antiguedad
    candidatas = [f["_id"] async for f in col(f"{BUCKET_FOTOS}.files").find({"uploadDate": {"$lt": limite}}, {"_id": 1})]
    if not candidatas:
        return 0

    en_uso: set[ObjectId] = set()
    async for m in col(MASCOTAS).find({"fotos": {"$regex": "/fotos/"}}, {"fotos": 1}):
        en_uso.update(i for i in map(id_foto, m["fotos"]) if i)
    async for s in col(SOLICITUDES).find({"mascota.foto": {"$regex": "/fotos/"}}, {"mascota.foto": 1}):
        if i := id_foto(s["mascota"]["foto"]):
            en_uso.add(i)

    borradas = 0
    for foto_id in candidatas:
        if foto_id in en_uso:
            continue
        try:
            await bucket_fotos().delete(foto_id)
            borradas += 1
        except NoFile:
            pass
    return borradas
