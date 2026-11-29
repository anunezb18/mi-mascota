# docs/

Documentación académica y técnica del proyecto.

## Modelo documental

![Modelo documental de MiMascota](diagramas/modelo-documental.png)

Las cinco colecciones de la base `mimascota` y el bucket de GridFS, con sus campos, sus índices, los patrones de modelado (referencia, embebido, copia y polimórfico) y las transacciones multidocumento. El detalle de cada decisión está en [database/README.md](../database/README.md).

| Archivo | Contenido |
|---|---|
| `diagramas/modelo-documental.png` | Imagen del modelo, lista para el informe o la presentación |
| `diagramas/modelo-documental.html` | Fuente editable. Se abre en el navegador; las relaciones se dibujan según la maquetación |

Para regenerar la imagen después de editar el HTML (Chrome en Windows, desde Git Bash):

```bash
cd docs/diagramas
CHROME="/c/Program Files/Google/Chrome/Application/chrome.exe"
URL="file:///$(pwd -W)/modelo-documental.html"
# 1. Alto de la página, que el script deja en <body data-alto="...">
"$CHROME" --headless=new --virtual-time-budget=15000 --dump-dom "$URL" | grep -o 'data-alto="[0-9]*"'
# 2. Captura a doble resolución con ese alto
"$CHROME" --headless=new --hide-scrollbars --force-device-scale-factor=2 --window-size=1920,<alto> \
  --virtual-time-budget=15000 --screenshot="$(pwd -W)/modelo-documental.png" "$URL"
```

## Carpetas

| Carpeta | Contenido |
|---|---|
| `anteproyecto/` | Documento del anteproyecto (PDF/DOCX) y sus versiones. |
| `diagramas/` | Modelo documental y demás diagramas, cada uno con su fuente editable. |

> La documentación interactiva de la API no vive aquí: FastAPI la genera en `http://localhost:8000/docs`.
