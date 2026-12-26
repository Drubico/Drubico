# Las piezas y quién habla con quién

Un script junta datos, dibuja imágenes SVG y el README del perfil las muestra.

```mermaid
---
config:
  flowchart:
    wrappingWidth: 260
---
flowchart TB
  accTitle: De los datos al perfil
  accDescr: Un script lee el estado del servidor, de Uptime Kuma y de las webs públicas, y guarda lo último que supo. Con eso dibuja las imágenes que muestra el README del perfil.

  servidor(["Servidor"]):::fuera --> generar["Generador<br/>scripts/generate.py"]
  kuma(["Uptime Kuma"]):::fuera --> generar
  webs(["Webs públicas"]):::fuera --> generar
  generar <-->|"lo último"| datos[("Datos<br/>assets/data.json")]
  generar -->|"dibuja"| svg["Imágenes SVG<br/>assets/"]
  svg --> perfil["Perfil de GitHub<br/>README.md"]

  classDef fuera fill:none,stroke-dasharray:4 3
```

- Los SVG se generan: un cambio a mano en `assets/` se pierde la próxima vez que corra el script.
- El repositorio es público. En los datos solo va lo que se puede enseñar: ni direcciones internas ni nombres de equipos.
