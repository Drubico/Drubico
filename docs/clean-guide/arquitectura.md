# Las piezas y quién habla con quién

Un script junta datos, dibuja imágenes SVG y el README del perfil las muestra.

```mermaid
flowchart LR
  servidor["Salud del servidor"] --> generar["Generador<br/>scripts/generate.py"]
  kuma["Uptime Kuma"] --> generar
  webs["Webs públicas"] --> generar
  generar --> datos["Datos<br/>assets/data.json"]
  datos --> svg["Imágenes SVG<br/>assets/"]
  svg --> perfil["Perfil de GitHub<br/>README.md"]
```

- Los SVG se generan: un cambio a mano en `assets/` se pierde la próxima vez que corra el script.
- El repositorio es público. En los datos solo va lo que se puede enseñar: ni direcciones internas ni nombres de equipos.
