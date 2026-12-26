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

## Actualizar los datos y dibujar

```mermaid
---
config:
  sequence:
    width: 150
    actorMargin: 10
    wrap: true
    mirrorActors: false
---
sequenceDiagram
  accTitle: Qué pasa al actualizar los gráficos del perfil
  accDescr: El script parte de lo último guardado y pregunta a cada fuente por separado. Si una falla conserva su valor anterior y sigue. Al final dibuja las seis imágenes y guarda los datos.

  participant tu as Tú
  participant script as Generador<br/>generate.py
  participant fuentes as Servidor, Uptime<br/>Kuma y webs
  participant assets as Archivos<br/>assets/

  tu->>script: python3 generate.py
  script->>assets: lee data.json
  opt sin --offline
    loop cada fuente
      script->>fuentes: estado de ahora
      alt contesta
        fuentes-->>script: dato nuevo
      else falla
        Note over script: Escribe FALLÓ y deja el dato anterior
      end
    end
  end
  script->>assets: seis SVG, claros y oscuros
  opt sin --offline
    script->>assets: guarda data.json
  end
  Note over tu: Lee la salida y confirma script, datos y SVG juntos
```

- Ninguna tarea lo corre sola: los gráficos valen para el día en que se generaron.
