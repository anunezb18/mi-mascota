"""Pruebas de integración contra la API en ejecución con los datos de demostración.

Uso (con `docker compose up` corriendo):
    pip install -r requirements-dev.txt
    pytest tests/integration -v

Variables opcionales: API_URL (por defecto http://localhost:8000/api) y WS_URL.
Las pruebas crean cuentas propias con correos únicos, así que pueden repetirse;
los registros que crean quedan en la base de datos.
"""

import json
import os
import struct
import uuid
import zlib

import httpx
import pytest
from websockets.sync.client import connect

API = os.getenv("API_URL", "http://localhost:8000/api")
WS = os.getenv("WS_URL", "ws://localhost:8000/ws/notificaciones")
CLAVE_DEMO = "MiMascota2026"


@pytest.fixture(scope="module")
def http():
    with httpx.Client(base_url=API, timeout=15) as cliente:
        yield cliente


def login(http: httpx.Client, correo: str, contrasena: str = CLAVE_DEMO) -> dict:
    r = http.post("/auth/login", json={"correo": correo, "contrasena": contrasena})
    assert r.status_code == 200, r.text
    return r.json()


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def unico(prefijo: str) -> str:
    return f"{prefijo}.{uuid.uuid4().hex[:8]}@pruebas.co"


def nit_aleatorio() -> str:
    from app.modules.fundaciones.nit import digito_verificacion

    base = f"9{uuid.uuid4().int % 10**8:08d}"
    return f"{base[:3]}.{base[3:6]}.{base[6:]}-{digito_verificacion(base)}"


def png_minimo() -> bytes:
    def bloque(tipo: bytes, datos: bytes) -> bytes:
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos))

    return (
        b"\x89PNG\r\n\x1a\n"
        + bloque(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + bloque(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + bloque(b"IEND", b"")
    )


PERFIL = {
    "tipo_vivienda": "casa",
    "tiene_patio": True,
    "horas_disponibles": 6,
    "tiene_ninos": False,
    "tiene_otras_mascotas": False,
    "otras_mascotas": [],
    "experiencia_previa": True,
    "especies_preferidas": ["perro"],
    "tamanos_preferidos": ["mediano"],
}


def mascota_payload(nombre: str) -> dict:
    return {
        "nombre": nombre,
        "especie": "perro",
        "raza": "Mestizo",
        "sexo": "macho",
        "edad_meses": 18,
        "tamano": "mediano",
        "esterilizado": True,
        "descripcion": "Perro de prueba muy tranquilo y cariñoso, ideal para una familia con patio.",
        "temperamento": ["tranquilo", "carinoso"],
        "fotos": ["https://images.dog.ceo/breeds/mix/uhie.jpg"],
        "atributos_especie": {
            "nivel_energia": "medio",
            "necesita_patio": False,
            "apto_con_ninos": True,
            "apto_con_gatos": True,
            "entrenado": True,
        },
        "ubicacion": {"type": "Point", "coordinates": [-74.0836, 4.7417]},
        "historial_medico": [{"fecha": "2026-01-10T12:00:00Z", "tipo": "vacuna", "descripcion": "Vacuna múltiple"}],
    }


def test_salud(http):
    assert http.get("/health").json()["estado"] == "ok"


def test_inicio_de_sesion(http):
    sesion = login(http, "adoptante@mimascota.co")
    assert sesion["usuario"]["rol"] == "adoptante" and "contrasena_hash" not in sesion["usuario"]
    assert http.post("/auth/login", json={"correo": "adoptante@mimascota.co", "contrasena": "mala1234"}).status_code == 401
    assert http.post("/auth/login", json={"correo": "mariana.lozano@correo.co", "contrasena": CLAVE_DEMO}).status_code == 403
    assert http.get("/auth/me").status_code == 401


def test_catalogo(http):
    todas = http.get("/mascotas").json()
    assert todas and all(m["estado"] != "adoptada" for m in todas)
    assert http.get("/mascotas", params={"q": "simon"}).json()[0]["nombre"] == "Simón"
    rasgos = http.get("/mascotas", params=[("temperamento", "jugueton"), ("temperamento", "activo")]).json()
    assert all({"jugueton", "activo"} <= set(m["temperamento"]) for m in rasgos)
    assert all(m["edad_meses"] < 12 for m in http.get("/mascotas", params={"etapa": "cachorro"}).json())
    cerca = http.get("/mascotas", params={"lat": 4.6534, "lng": -74.0636, "radio_km": 5}).json()
    distancias = [m["distancia_km"] for m in cerca]
    assert distancias == sorted(distancias) and max(distancias) <= 5
    assert http.get("/mascotas/000000000000000000000000").status_code == 404


def test_flujo_completo_de_adopcion(http):
    admin = login(http, "admin@mimascota.co")

    # 1. Registro de fundación: queda pendiente y no puede publicar
    correo_f = unico("fundacion")
    datos_f = {
        "rol": "fundacion",
        "nombre": "Representante de Prueba",
        "correo": correo_f,
        "contrasena": "Clave12345",
        "telefono": "3001234567",
        "fundacion": {
            "nombre": f"Fundación Prueba {uuid.uuid4().hex[:4]}",
            "nit": "900.123.456-1",
            "descripcion": "Fundación creada por las pruebas de integración de MiMascota en Bogotá.",
            "direccion": "Calle 1 # 2-3",
            "ciudad": "Bogotá",
        },
    }
    assert http.post("/auth/registro", json=datos_f).status_code == 422  # dígito de verificación inválido
    datos_f["fundacion"]["nit"] = nit_aleatorio()
    r = http.post("/auth/registro", json=datos_f)
    assert r.status_code == 201, r.text
    fundacion = r.json()
    hf = auth(fundacion["access_token"])
    mia = http.get("/fundaciones/me", headers=hf).json()
    assert mia["estado_validacion"] == "pendiente"
    assert http.post("/mascotas", json=mascota_payload("Prueba"), headers=hf).status_code == 403

    # 2. El administrador fue notificado y la aprueba
    avisos = http.get("/notificaciones", headers=auth(admin["access_token"])).json()
    assert any(datos_f["fundacion"]["nombre"] in n["mensaje"] for n in avisos)
    r = http.patch(
        f"/admin/fundaciones/{mia['_id']}/validacion",
        json={"estado_validacion": "aprobada"},
        headers=auth(admin["access_token"]),
    )
    assert r.status_code == 200 and r.json()["representante"]["correo"] == correo_f
    assert http.patch(
        f"/admin/fundaciones/{mia['_id']}/validacion",
        json={"estado_validacion": "rechazada", "motivo_rechazo": "Motivo de prueba"},
        headers=auth(admin["access_token"]),
    ).status_code == 409

    # 3. Publica una mascota, la edita, agrega historial y sube una foto (GridFS)
    r = http.post("/mascotas", json=mascota_payload("Rufo"), headers=hf)
    assert r.status_code == 201, r.text
    rufo = r.json()
    assert rufo["estado"] == "disponible" and rufo["fundacion"]["nombre"] == datos_f["fundacion"]["nombre"]
    assert http.patch(f"/mascotas/{rufo['_id']}", json={"especie": "gato"}, headers=hf).status_code == 422
    assert http.patch(f"/mascotas/{rufo['_id']}", json={"nombre": "Rufo II"}, headers=hf).json()["nombre"] == "Rufo II"
    r = http.post(
        f"/mascotas/{rufo['_id']}/historial-medico",
        json={"fecha": "2026-03-01T12:00:00Z", "tipo": "desparasitacion", "descripcion": "Desparasitación interna"},
        headers=hf,
    )
    assert [h["tipo"] for h in r.json()["historial_medico"]] == ["desparasitacion", "vacuna"]
    r = http.post("/mascotas/fotos", files={"archivo": ("foto.png", png_minimo(), "image/png")}, headers=hf)
    assert r.status_code == 201, r.text
    foto = httpx.get(r.json()["url"])
    assert foto.status_code == 200 and foto.headers["content-type"] == "image/png"
    assert http.post("/mascotas/fotos", files={"archivo": ("a.txt", b"hola", "text/plain")}, headers=hf).status_code == 422

    # 4. Dos adoptantes nuevos; sin perfil no pueden solicitar
    adoptantes = []
    for i in range(2):
        r = http.post(
            "/auth/registro",
            json={"rol": "adoptante", "nombre": f"Adoptante Prueba {i}", "correo": unico("adoptante"), "contrasena": "Clave12345", "ciudad": "Bogotá"},
        )
        assert r.status_code == 201, r.text
        adoptantes.append(auth(r.json()["access_token"]))
    solicitud = {"mascota_id": rufo["_id"], "mensaje": "Me encantaría adoptar a Rufo, tengo casa con patio y tiempo."}
    assert http.post("/solicitudes", json=solicitud, headers=adoptantes[0]).status_code == 422
    assert http.get("/recomendaciones", headers=adoptantes[0]).status_code == 409
    for h in adoptantes:
        assert http.put("/usuarios/me/perfil-estilo-vida", json=PERFIL, headers=h).status_code == 200
    recomendaciones = http.get("/recomendaciones", headers=adoptantes[0]).json()
    assert recomendaciones and all(r["compatibilidad"] >= 60 and len(r["razones"]) <= 3 for r in recomendaciones)

    # 5. La fundación recibe la solicitud en tiempo real (change stream -> WebSocket)
    with connect(f"{WS}?token={fundacion['access_token']}", open_timeout=10) as ws:
        r = http.post("/solicitudes", json=solicitud, headers=adoptantes[0])
        assert r.status_code == 201, r.text
        primera = r.json()
        mensaje = json.loads(ws.recv(timeout=10))
        assert mensaje["evento"] == "notificacion" and mensaje["datos"]["tipo"] == "solicitud_recibida"
    assert http.get(f"/mascotas/{rufo['_id']}").json()["estado"] == "en_proceso"
    assert http.post("/solicitudes", json=solicitud, headers=adoptantes[0]).status_code == 409
    segunda = http.post("/solicitudes", json=solicitud, headers=adoptantes[1]).json()
    assert http.get("/fundaciones/me/indicadores", headers=hf).json()["solicitudes_pendientes"] == 2

    # 6. Aprobación transaccional: rechaza la otra y marca la mascota como adoptada
    assert http.patch(f"/solicitudes/{primera['_id']}/resolver", json={"estado": "rechazada"}, headers=hf).status_code == 422
    r = http.patch(f"/solicitudes/{primera['_id']}/resolver", json={"estado": "aprobada", "nota": "¡Bienvenido!"}, headers=hf)
    assert r.status_code == 200 and r.json()["estado"] == "aprobada"
    otra = next(s for s in http.get("/solicitudes/mias", headers=adoptantes[1]).json() if s["_id"] == segunda["_id"])
    assert otra["estado"] == "rechazada" and "automáticamente" in otra["historial_estados"][-1]["nota"]
    assert http.get(f"/mascotas/{rufo['_id']}").json()["estado"] == "adoptada"
    assert rufo["_id"] not in {m["_id"] for m in http.get("/mascotas").json()}
    assert http.patch(f"/solicitudes/{primera['_id']}/resolver", json={"estado": "rechazada", "nota": "x" * 12}, headers=hf).status_code == 409
    tipos = {n["tipo"] for n in http.get("/notificaciones", headers=adoptantes[1]).json()}
    assert "solicitud_rechazada" in tipos

    # 7. Rechazar la única pendiente devuelve la mascota a disponible
    luna = http.post("/mascotas", json=mascota_payload("Luna Prueba"), headers=hf).json()
    s = http.post("/solicitudes", json={**solicitud, "mascota_id": luna["_id"]}, headers=adoptantes[1]).json()
    http.patch(f"/solicitudes/{s['_id']}/resolver", json={"estado": "rechazada", "nota": "Buscamos un hogar con más tiempo."}, headers=hf)
    assert http.get(f"/mascotas/{luna['_id']}").json()["estado"] == "disponible"

    # 8. Cuenta: el nombre se propaga a las copias en solicitudes y cambia la contraseña
    http.patch("/usuarios/me", json={"nombre": "Adoptante Renombrado", "telefono": ""}, headers=adoptantes[0])
    assert http.get("/solicitudes/mias", headers=adoptantes[0]).json()[0]["adoptante"]["nombre"] == "Adoptante Renombrado"
    assert http.put("/usuarios/me/contrasena", json={"contrasena_actual": "mala", "contrasena_nueva": "Nueva12345"}, headers=adoptantes[0]).status_code == 400
    assert http.put("/usuarios/me/contrasena", json={"contrasena_actual": "Clave12345", "contrasena_nueva": "Nueva12345"}, headers=adoptantes[0]).status_code == 204

    # 9. Notificaciones: contador y marcar todas como leídas
    total = http.get("/notificaciones/no-leidas/total", headers=hf).json()["total"]
    assert total >= 1
    assert http.patch("/notificaciones/leer-todas", headers=hf).json()["actualizadas"] == total
    assert http.get("/notificaciones/no-leidas/total", headers=hf).json()["total"] == 0


def test_administracion_de_usuarios(http):
    admin = login(http, "admin@mimascota.co")
    ha = auth(admin["access_token"])
    assert http.get("/admin/usuarios", headers=auth(login(http, "adoptante@mimascota.co")["access_token"])).status_code == 403
    assert len(http.get("/admin/fundaciones", params={"q": "901678"}, headers=ha).json()) == 1
    assert len(http.get("/admin/fundaciones", params={"q": "engativa"}, headers=ha).json()) == 1
    assert all(not u["activo"] for u in http.get("/admin/usuarios", params={"activo": False}, headers=ha).json())

    r = http.post("/auth/registro", json={"rol": "adoptante", "nombre": "Cuenta Temporal", "correo": unico("temporal"), "contrasena": "Clave12345"})
    temporal = r.json()
    ht = auth(temporal["access_token"])
    assert http.patch(f"/admin/usuarios/{admin['usuario']['_id']}/estado", json={"activo": False}, headers=ha).status_code == 409
    assert http.patch(f"/admin/usuarios/{temporal['usuario']['_id']}/estado", json={"activo": False}, headers=ha).json()["activo"] is False
    assert http.get("/auth/me", headers=ht).status_code == 401
    assert http.post("/auth/login", json={"correo": temporal["usuario"]["correo"], "contrasena": "Clave12345"}).status_code == 403
    http.patch(f"/admin/usuarios/{temporal['usuario']['_id']}/estado", json={"activo": True}, headers=ha)
    assert http.get("/auth/me", headers=ht).status_code == 200


def fundacion_aprobada(http: httpx.Client, localidad: str | None = None) -> tuple[dict, dict]:
    """Registra una fundación nueva, la aprueba y devuelve (sesión, cabeceras)."""
    datos = {
        "rol": "fundacion",
        "nombre": "Representante de Prueba",
        "correo": unico("fundacion"),
        "contrasena": "Clave12345",
        "telefono": "3001234567",
        "fundacion": {
            "nombre": f"Fundación Prueba {uuid.uuid4().hex[:4]}",
            "nit": nit_aleatorio(),
            "descripcion": "Fundación creada por las pruebas de integración de MiMascota en Bogotá.",
            "direccion": "Calle 1 # 2-3",
            "ciudad": "Bogotá",
            **({"localidad": localidad} if localidad else {}),
        },
    }
    r = http.post("/auth/registro", json=datos)
    assert r.status_code == 201, r.text
    sesion = r.json()
    hf = auth(sesion["access_token"])
    fundacion_id = http.get("/fundaciones/me", headers=hf).json()["_id"]
    ha = auth(login(http, "admin@mimascota.co")["access_token"])
    r = http.patch(f"/admin/fundaciones/{fundacion_id}/validacion", json={"estado_validacion": "aprobada"}, headers=ha)
    assert r.status_code == 200, r.text
    return sesion, hf


def adoptante_con_perfil(http: httpx.Client, **extra) -> tuple[dict, dict]:
    r = http.post(
        "/auth/registro",
        json={"rol": "adoptante", "nombre": "Adoptante Prueba", "correo": unico("adoptante"), "contrasena": "Clave12345", **extra},
    )
    assert r.status_code == 201, r.text
    sesion = r.json()
    h = auth(sesion["access_token"])
    assert http.put("/usuarios/me/perfil-estilo-vida", json=PERFIL, headers=h).status_code == 200
    return sesion, h


def test_ubicacion_de_cuentas_nuevas(http):
    # Adoptante: la localidad del registro se convierte en una ubicación aproximada
    r = http.post(
        "/auth/registro",
        json={"rol": "adoptante", "nombre": "Adoptante Lejano", "correo": unico("adoptante"), "contrasena": "Clave12345", "localidad": "Atlantis"},
    )
    assert r.status_code == 422
    sesion, h = adoptante_con_perfil(http, ciudad="Bogotá", localidad="suba")
    assert sesion["usuario"]["localidad"] == "Suba"
    assert sesion["usuario"]["ubicacion"]["coordinates"] == [-74.0836, 4.7417]
    # Con ubicación, la cercanía deja de ser neutra: cada recomendación trae la distancia
    assert all("distancia_km" in rec["mascota"] for rec in http.get("/recomendaciones", headers=h).json())

    # Mi cuenta: punto exacto, cambio de localidad y eliminación
    assert http.put("/usuarios/me/ubicacion", json={}, headers=h).status_code == 422
    assert http.put("/usuarios/me/ubicacion", json={"localidad": "Marte"}, headers=h).status_code == 422
    punto = {"type": "Point", "coordinates": [-74.05, 4.66]}
    u = http.put("/usuarios/me/ubicacion", json={"ubicacion": punto}, headers=h).json()
    assert u["ubicacion"] == punto and "localidad" not in u
    u = http.put("/usuarios/me/ubicacion", json={"localidad": "Kennedy"}, headers=h).json()
    assert u["localidad"] == "Kennedy" and u["ubicacion"]["coordinates"] == [-74.1469, 4.628]
    u = http.delete("/usuarios/me/ubicacion", headers=h).json()
    assert "ubicacion" not in u and "localidad" not in u

    # Fundación: la sede queda en el centro de su localidad y se puede precisar
    _, hf = fundacion_aprobada(http, localidad="engativa")
    mia = http.get("/fundaciones/me", headers=hf).json()
    assert mia["localidad"] == "Engativá" and mia["ubicacion"]["coordinates"] == [-74.111, 4.707]
    sede = {"type": "Point", "coordinates": [-74.1, 4.71]}
    assert http.put("/fundaciones/me/ubicacion", json={"ubicacion": sede}, headers=hf).json()["ubicacion"] == sede
    assert http.put("/fundaciones/me/ubicacion", json={"ubicacion": sede}, headers=h).status_code == 403


def test_fundacion_desactivada_oculta_sus_mascotas(http):
    ha = auth(login(http, "admin@mimascota.co")["access_token"])
    sesion_f, hf = fundacion_aprobada(http)
    tobi = http.post("/mascotas", json=mascota_payload("Tobi Prueba"), headers=hf).json()
    assert tobi["fundacion"]["activa"] is True
    _, h = adoptante_con_perfil(http)
    solicitud = {"mascota_id": tobi["_id"], "mensaje": "Quiero adoptar a Tobi, tengo casa con patio y mucho tiempo."}
    pendiente = http.post("/solicitudes", json=solicitud, headers=h).json()

    # El administrador desactiva la cuenta: la mascota desaparece y la solicitud se cierra
    cuenta_id = sesion_f["usuario"]["_id"]
    assert http.patch(f"/admin/usuarios/{cuenta_id}/estado", json={"activo": False}, headers=ha).status_code == 200
    assert tobi["_id"] not in {m["_id"] for m in http.get("/mascotas").json()}
    assert tobi["_id"] not in {m["_id"] for m in http.get("/mascotas", params={"lat": 4.7417, "lng": -74.0836}).json()}
    assert http.get(f"/mascotas/{tobi['_id']}").status_code == 404
    assert tobi["_id"] not in {r["mascota"]["_id"] for r in http.get("/recomendaciones", headers=h).json()}
    assert http.post("/solicitudes", json=solicitud, headers=h).status_code == 404
    cerrada = next(s for s in http.get("/solicitudes/mias", headers=h).json() if s["_id"] == pendiente["_id"])
    assert cerrada["estado"] == "rechazada" and "ya no está activa" in cerrada["historial_estados"][-1]["nota"]

    # Al reactivarla vuelve al catálogo, disponible para nuevas solicitudes
    assert http.patch(f"/admin/usuarios/{cuenta_id}/estado", json={"activo": True}, headers=ha).status_code == 200
    visible = http.get(f"/mascotas/{tobi['_id']}")
    assert visible.status_code == 200 and visible.json()["estado"] == "disponible"
    assert http.post("/solicitudes", json=solicitud, headers=h).status_code == 201


def test_fotos_quitadas_se_borran_de_gridfs(http):
    _, hf = fundacion_aprobada(http)

    def subir() -> str:
        r = http.post("/mascotas/fotos", files={"archivo": ("foto.png", png_minimo(), "image/png")}, headers=hf)
        assert r.status_code == 201, r.text
        return r.json()["url"]

    portada, quitada, compartida = subir(), subir(), subir()
    a = http.post("/mascotas", json={**mascota_payload("Foto A"), "fotos": [portada, quitada, compartida]}, headers=hf).json()
    http.post("/mascotas", json={**mascota_payload("Foto B"), "fotos": [compartida]}, headers=hf)

    r = http.patch(f"/mascotas/{a['_id']}", json={"fotos": [portada]}, headers=hf)
    assert r.status_code == 200 and r.json()["fotos"] == [portada]
    assert httpx.get(quitada).status_code == 404  # nadie la usa: se borró de GridFS
    assert httpx.get(compartida).status_code == 200  # otra mascota la sigue usando
    assert httpx.get(portada).status_code == 200
