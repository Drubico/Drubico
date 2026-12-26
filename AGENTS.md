# Perfil de GitHub de Diego Rubí

`README.md` es lo que se ve en la portada de su perfil de GitHub. Los gráficos de terminal, rack y stack son SVG que genera un script en Python, cada uno en versión clara y oscura. El repo es público.

## Comandos

- Volver a dibujar con los datos guardados: `python3 scripts/generate.py --offline`
- Actualizar los datos y dibujar: `python3 scripts/generate.py`, en el propio servidor. Lee sus métricas y la base de Uptime Kuma en solo lectura; si está en otra ruta, se indica con `KUMA_DB`.

No hay pruebas ni dependencias: solo la biblioteca estándar. Si no tocaste nada, `--offline` deja los SVG idénticos, así que `git diff` enseña justo lo que cambió.

## Dónde está

| Qué | Dónde |
|---|---|
| Texto, proyectos destacados y trayectoria | `README.md` |
| Órdenes que «escribe» la terminal | `render_terminal`, en `scripts/generate.py` |
| Servicios que salen en el rack | `PUBLIC_APPS` y `render_rack`, en `scripts/generate.py` |
| Tecnologías del stack | `render_stack`, en `scripts/generate.py` |
| Colores de cada tema | `THEMES`, en `scripts/generate.py` |
| Últimos datos recogidos | `assets/data.json`; lo escribe el script |
| Capturas de los proyectos | `assets/*.webp` |
| Letras que se incrustan en los SVG, con su licencia | `scripts/fonts/` |
| Imágenes de diseños anteriores, que el README no usa | `assets/images/` |

## Reglas

- **En el rack y en `assets/data.json` solo sale lo público.** Un servicio aparece únicamente si está en `PUBLIC_APPS`. De los internos se cuenta cuántos hay, nunca su nombre ni su dirección.
- **Los SVG no se editan a mano.** Cambia `scripts/generate.py`, genera y confirma el script y los SVG juntos.
- **Un proyecto que entra o sale del perfil** se cambia en la tabla de `README.md` y se mira si la terminal también lo nombra, en el `ls projects/` de `render_terminal`.
- **Un servicio público que se retira** se quita de `PUBLIC_APPS` y del texto que va debajo del rack en `README.md`.
- **Cargos, fechas y nivel de inglés son los mismos que en el portafolio y el CV.** Si cambian allí, cambian aquí.
- **Las imágenes se enlazan con ruta relativa**, y cada gráfico va en un `<picture>` con su versión oscura y la clara de respaldo.

## Cuidado con

- Los datos son una foto del momento en que se corrió el script: ninguna tarea los actualiza. La fecha sale en la terminal y en el rack.
- Si una fuente falla, el script sigue, conserva el último valor de `assets/data.json` y lo avisa con «FALLÓ» en la salida. Léela antes de confirmar.
- Una línea de más de 98 caracteres en la terminal, de más de 52 en el stack o una animación demasiado larga detienen el script con un error.
- Las letras incluidas solo cubren el alfabeto latino. Un símbolo de fuera se verá con la letra del sistema de cada persona.
- GitHub Pages publica también esta rama, con el tema de `_config.yml`: lo que se suba queda además en la web.

## Decisiones

- 2026-11-25 · Gráficos propios en vez de tarjetas de servicios externos, que no se adaptaban al tema claro u oscuro.
- 2026-12-22 · Las capturas son copias guardadas en `assets/`. Se enlazaban desde el portafolio y dejaron de verse cuando cambió de estructura. Si allí se renuevan, hay que copiarlas aquí.

## Temas

| Si vas a tocar… | Lee antes |
|---|---|
| Las piezas, o no conoces el proyecto | `docs/clean-guide/arquitectura.md` |
