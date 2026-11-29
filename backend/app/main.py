"""MiMascota API: FastAPI + MongoDB (replica set)."""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import settings
from app.core.errors import registrar_manejadores
from app.db.mongo import conectar, desconectar
from app.modules.mascotas.service import limpiar_fotos_huerfanas
from app.realtime.change_stream import escuchar_notificaciones
from app.realtime.conexiones import gestor
from app.realtime.router import router as realtime_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("mimascota")

# Cada cuánto se buscan fotos de GridFS que ya no usa ninguna mascota
INTERVALO_LIMPIEZA_FOTOS = 6 * 60 * 60


async def limpieza_periodica_de_fotos() -> None:
    while True:
        try:
            if borradas := await limpiar_fotos_huerfanas():
                log.info("GridFS: %d fotos huérfanas borradas", borradas)
        except Exception:  # noqa: BLE001 - un fallo puntual no debe detener la tarea
            log.exception("Falló la limpieza de fotos huérfanas")
        await asyncio.sleep(INTERVALO_LIMPIEZA_FOTOS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await conectar()
    tareas = [
        asyncio.create_task(escuchar_notificaciones(gestor)),
        asyncio.create_task(limpieza_periodica_de_fotos()),
    ]
    yield
    for tarea in tareas:
        tarea.cancel()
    for tarea in tareas:
        with suppress(asyncio.CancelledError):
            await tarea
    await desconectar()


app = FastAPI(
    title=settings.app_name,
    description="API de MiMascota: adopción de mascotas entre fundaciones y adoptantes de Bogotá.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
registrar_manejadores(app)

app.include_router(api_router, prefix=settings.api_prefix)
app.include_router(realtime_router)
