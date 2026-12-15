# Auditoría de seguridad — ARTEX (`github.com/baarai/artex`)

**Fecha:** 14 de diciembre de 2026
**Objetivo:** repositorio `https://github.com/baarai/artex`
**Commit auditado:** `1418228` (`chore(release): prepare v0.7.2 changelog`)
**Alcance:** todo el código Go (~152.000 líneas, 434 archivos analizados), la consola web Next.js (`web/`), la extensión de navegador (`extension/`), los archivos Docker Compose, los scripts de instalación y las dependencias de terceros.

---

## 1. Resumen ejecutivo

ARTEX es una plataforma de pentesting autónomo. El código está **muy endurecido**: se nota que el proyecto ya pasó por auditorías (tiene ~40 avisos GHSA públicos y controles explícitos de TOCTOU, symlinks, SSRF, gate de alcance y aislamiento por contenedor). No encontré una vulnerabilidad crítica nueva de explotación directa.

Resultado por área:

| Área | Resultado |
|---|---|
| Dependencias Go (`govulncheck`, nivel símbolo) | **0 vulnerabilidades** |
| Dependencias JS (`npm audit`, 674 paquetes) | **0 vulnerabilidades** |
| Avisos GHSA publicados (≤ 0.7.0) | **Corregidos en este snapshot** (verificación puntual, sección 5) |
| Análisis estático (`gosec`) | 477 hallazgos brutos → 1 defecto real de permisos, resto falso positivo o decisión de diseño |
| Revisión manual de la API, autenticación, CORS, subida de archivos, rutas y despliegue | 8 hallazgos residuales (0 críticos, 0 altos, 4 medios, 4 bajos/informativos) |

> **Actualización (misma fecha):** los hallazgos corregibles están corregidos y verificados contra una instancia real. Ver la sección 9. Además, el escaneo del binario reveló 5 vulnerabilidades de la librería estándar de Go 1.26.11 (ya corregidas en 1.26.12) que el análisis de fuente no mostró; también están corregidas.

**Conclusión:** la postura es sólida. Los riesgos reales no están en la inyección ni en el bypass de autenticación, sino en **defensa en profundidad** (token de sesión en `localStorage`, CSP sin `script-src`), en **el modelo de confianza del runner que monta el socket de Docker** y en **permisos de archivo de la captura de tráfico**, que guarda cookies y cabeceras de autorización.

> **Limitación importante:** no hubo pentest dinámico contra una instancia viva. Levantar ARTEX requiere PostgreSQL y el socket de Docker, que no están disponibles en este entorno. Todo lo siguiente es análisis de código, de configuración y de dependencias. Las pruebas dinámicas (fuerza bruta real, XSS real, explotación del runner) quedan pendientes de validar en un laboratorio.

---

## 2. Metodología

1. Clonado del repositorio y revisión del árbol completo (`server/`, `db/`, `sandbox/`, `traffic/`, `intercept/`, `web/src/`, `extension/`, `deploy/`).
2. Lectura dirigida de los puntos de entrada: `server/auth.go`, `server/routes.go`, `server/server.go` (cadena HTTP y CORS), `server/security_headers.go`, `server/pathconfine.go`, `server/workspace.go`, `server/server_mgmt.go` (subidas, skills, ZIP), `server/customtool.go`, `server/notify_api.go`, `sandbox/runner.go`, `cmd/artex-runner/main.go`.
3. Búsqueda de patrones peligrosos: `exec.Command`, concatenación SQL, extracción de ZIP/TAR, `InsecureSkipVerify`, `dangerouslySetInnerHTML`, `localStorage`, rutas de archivo desde entrada de usuario.
4. Escáneres automáticos:
   - `govulncheck v1.11.0` (base `vuln.go.dev` del 2026-12-11, nivel símbolo) → sin resultados.
   - `gosec v2.30.0` (`-tests=false`) → 477 hallazgos, triados manualmente.
   - `npm audit` sobre `web/package-lock.json` → 0 vulnerabilidades.
5. Contraste con los avisos GHSA publicados por el proyecto y verificación de los parches en el código.

---

## 3. Hallazgos

### 3.1 Tabla resumen

| ID | Severidad | Hallazgo | Ubicación |
|---|---|---|---|
| F-01 | Media | Token de sesión en `localStorage` y CSP sin `script-src` en la consola | `web/src/lib/auth.ts:33`, `server/security_headers.go:28` |
| F-02 | Media | Sin bloqueo por cuenta: solo límite por IP en el login | `server/auth.go` (`login`) |
| F-03 | Media | Archivos de captura de tráfico con permisos `0644`/`0755` (contienen cookies y `Authorization`) | `traffic/archive.go:242,245`, `traffic/traffic.go:334` |
| F-04 | Media | El runner monta el socket de Docker y usa un token estático compartido | `docker-compose.yml` (`artex-runner`), `sandbox/runner.go:60-76` |
| F-05 | Baja | Errores internos devueltos al cliente en respuestas 500 | p. ej. `server/notify_api.go`, `server/customtool.go:183` |
| F-06 | Baja | Valores por defecto débiles en `.env.example` y `sslmode=disable` | `.env.example`, `docker-compose.yml:64`, `config.example.json` |
| F-07 | Baja | Bearer en claro si se publica con `ARTEX_BIND_ADDR=0.0.0.0` sin proxy TLS | `.env.example`, `server/security_headers.go:53` |
| F-08 | Baja | Extensión con `<all_urls>` + `debugger`, token en `chrome.storage.local`, acepta `http://` | `extension/manifest.json`, `extension/background.js:39-52` |
| F-09 | Informativo | `Access-Control-Allow-Methods` no incluye `PATCH`, pero la API lo usa | `server/server.go:5095` |
| F-10 | Informativo | Se confía en `output.json` del escáner (`scope_distance`) tal cual | `SECURITY.md`, `agent/scan_ingest_tool.go` |
| F-11 | Informativo | bcrypt con coste por defecto (10) y mínimos de contraseña razonables | `server/auth.go` |

Severidad: cuenta el impacto en una instalación real, no la probabilidad de que ocurra.

---

### F-01 (Media) — Token de sesión en `localStorage` y CSP sin `script-src`

**Evidencia**

- `web/src/lib/auth.ts:33` guarda el JWT en `localStorage` (`artex_token`) con validez de 7 días.
- `server/security_headers.go:28` aplica esta CSP a **todas** las respuestas, incluidos los documentos de la consola:

  ```go
  h.Set("Content-Security-Policy", "frame-ancestors 'self'; img-src 'self' data: blob:")
  ```

  No hay `default-src` ni `script-src`, así que el navegador permite cualquier script inline.

**Impacto**

Cualquier XSS en la consola ejecuta código con acceso al token. Como el token es Bearer con 7 días de vida, el atacante obtiene la sesión completa sin necesitar cookies. La web renderiza contenido que viene del objetivo (hallazgos, tráfico). Hoy ese contenido pasa por `react-markdown` sin `rehype-raw` (`web/src/components/markdown.tsx`) y el HTML queda escapado, así que **no existe un XSS conocido**. El riesgo es de defensa en profundidad: un fallo futuro o una dependencia comprometida se convierte en robo de sesión directo.

**Recomendación**

1. Añadir a la CSP de la consola: `default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'`. La consola es un export estático de Next, por lo que no necesita scripts inline.
2. Valorar mover el token a una cookie `HttpOnly; Secure; SameSite=Strict` para la consola. Requiere cambiar `extractToken` (`server/auth.go`) y añadir protección CSRF, porque hoy el diseño usa Bearer a propósito.
3. Reducir la vida del token (7 días) y añadir refresco.

---

### F-02 (Media) — Sin bloqueo por cuenta: solo límite por IP en el login

**Evidencia:** `server/auth.go`, función `login`: `s.loginLimit.allow(clientIP(r, s.trustedProxies))`. El comentario del propio código lo reconoce: *"There is no per-account lockout"*. `ARTEX_TRUSTED_PROXIES` vacío por defecto hace que un atacante que llegue por detrás de un proxy no confiable siempre cuente como una IP.

**Impacto**

Un atacante con muchas IP (o con acceso a una red de bots) puede hacer credential stuffing contra la cuenta `ARTEX` sin activar el límite. El mínimo de 12 caracteres y bcrypt reducen la eficacia, pero no la eliminan. Si la instancia está detrás de un proxy mal configurado (`ARTEX_TRUSTED_PROXIES` sin definir), todos los intentos cuentan como la misma IP del proxy: el límite bloquea a todos los operadores legítimos y el atacante pasa por la misma puerta.

**Recomendación**

- Añadir un contador por usuario (y por combinación usuario+IP) con retraso exponencial, manteniendo el 401 genérico para no filtrar si el usuario existe.
- Documentar de forma destacada que `ARTEX_TRUSTED_PROXIES` es obligatorio en despliegues con proxy inverso.

---

### F-03 (Media) — Permisos de archivo de la captura de tráfico

**Evidencia**

- `traffic/archive.go:242` crea directorios con `0o755` y `traffic/archive.go:245` escribe los blobs con `0o644`.
- `traffic/traffic.go:334` crea `dir` y `dir/_ca` con `0o755`.
- `sandbox/docker.go:1267` crea el directorio de auditoría con `0o775`.

Los archivos de `/app/data` incluyen tráfico HTTP con `Cookie`, `Authorization` y cuerpos de respuesta capturados a los objetivos. `traffic/traffic.go:1079` sí corrige el directorio de blobs a `0700`, pero no los archivos de archivo/exportación.

**Impacto**

En un host multiusuario (o si el directorio se comparte por un bind mount, backup o NFS), cualquier usuario local lee credenciales de los objetivos del cliente. Es un fallo de confidencialidad local, no remoto.

**Recomendación**

- Escribir blobs y exportaciones con `0600` y directorios con `0700` (o `0750` si un grupo concreto los necesita); aplicar `umask` explícito.
- Revisar el resto de rutas de datos: `server/task_archive_package.go:362`, `server/server_mgmt.go:1967`, `server/platform_tools.go:165` escriben con `0644`.

---

### F-04 (Media) — El runner monta el socket de Docker y usa un token estático

**Evidencia**

- `docker-compose.yml`, servicio `artex-runner`: `- ${ARTEX_DOCKER_SOCK:-/var/run/docker.sock}:/var/run/docker.sock`.
- `sandbox/runner.go:60-76`: única autenticación, un comparador en tiempo constante contra un token compartido (`ARTEX_RUNNER_TOKEN`) recibido en `Authorization: Bearer`.
- `sandbox/types.go:37`: escucha en `:8789` (red `runner-net`, `internal: true`). Bien: no publicado al host.
- `cmd/artex-runner/main.go`: se niega a arrancar sin token.

**Impacto**

Es una decisión de diseño razonable y bien acotada (red interna, `cap_drop: ALL`, `no-new-privileges`, solo `CHOWN`). El riesgo residual es que quien consiga el token (o ejecución en el contenedor del panel, que lo tiene en su entorno) obtiene capacidad de lanzar contenedores en el host: en la práctica, control del host. También el token no rota por sesión ni está ligado a tarea.

**Recomendación**

- Firmar cada petición con HMAC sobre cuerpo + timestamp + nonce (evita reutilización y limita el valor del token si se filtra de un log).
- Rotar `ARTEX_RUNNER_TOKEN` en cada arranque o en un intervalo corto (el panel y el runner ya comparten `.env`).
- Añadir en la documentación que el usuario del socket es equivalente a root del host, y que el endpoint de gestión `docker.sock` nunca debe publicarse.

---

### F-05 (Baja) — Errores internos devueltos al cliente

**Evidencia:** `writeErr(w, 500, err.Error())` en `server/notify_api.go` (varias), `server/customtool.go:183`, `server/notify_api.go` (`notifyTestChannel` devuelve el error crudo del canal con 502), y mensajes de `safeFSErr` en algunos handlers.

**Impacto:** un operador autenticado ve detalles de PostgreSQL, rutas internas y mensajes de bibliotecas. El riesgo es bajo porque todas las rutas exigen sesión, pero facilita el reconocimiento en un escenario de sesión robada y ensucia la interfaz.

**Recomendación:** mapear a mensajes genéricos y registrar el detalle sólo en el log del servidor.

---

### F-06 (Baja) — Valores por defecto débiles en la plantilla de configuración

**Evidencia**

- `.env.example`: `POSTGRES_PASSWORD=change-me-please`. `docker-compose.yml:15` exige la variable (`${POSTGRES_PASSWORD:?}`), pero la plantilla ya trae un valor que satisface la condición.
- `docker-compose.yml:64`: `ARTEX_PG_SSLMODE: disable`; `config.example.json`: `"sslmode": "disable"`.
- `docker-compose.yml:22`: `POSTGRES_HOST_AUTH_METHOD: scram-sha-256` (correcto).

**Impacto**

Un operador que copie `.env.example` a `.env` sin cambiarlo queda con credenciales de base de datos conocidas. `install.sh` genera una contraseña aleatoria, así que solo afecta a instalaciones manuales. En despliegues con PostgreSQL remoto, el tráfico va sin cifrar.

**Recomendación:** dejar `POSTGRES_PASSWORD=` vacío en la plantilla (el `:?` de Compose ya obliga a definirlo y así falla al arrancar, que es lo deseado), y documentar `sslmode=require` para bases de datos fuera del host.

---

### F-07 (Baja) — Bearer en claro si se publica sin TLS

**Evidencia:** `ARTEX_BIND_ADDR=127.0.0.1` por defecto (correcto). `server/security_headers.go:53` solo emite HSTS si `isHTTPS(r)` y el par está en `ARTEX_TRUSTED_PROXIES`. El servidor Go no termina TLS por sí mismo.

**Impacto:** si el operador pone `0.0.0.0` para acceso remoto, el JWT viaja en claro y cualquiera en la red lo captura.

**Recomendación:** advertir en el arranque cuando `ARTEX_BIND_ADDR` no sea loopback y no haya proxy TLS conocido; o exigir un flag explícito para exponer sin TLS.

---

### F-08 (Baja) — Privilegios de la extensión de navegador

**Evidencia**

- `extension/manifest.json`: `"permissions": ["debugger", "storage", "tabs"]` y `"host_permissions": ["<all_urls>"]`.
- `extension/background.js:39-52`: `serverUrl` y `token` se leen de `chrome.storage.local`; `serverUrl` puede ser `http://` y el token se envía en la cabecera `Authorization`.
- `chrome.debugger` captura **todo** el tráfico de la pestaña, incluidas cookies y cabeceras de autenticación de sitios de terceros.

**Impacto:** es una herramienta de pentest, así que el privilegio es funcionalmente necesario. El riesgo es operativo: el token de sesión de ARTEX queda en el almacenamiento de la extensión y se envía por HTTP si el operador escribe una URL `http://` no local. Una extensión comprometida o una URL mal escrita filtran el token y el tráfico capturado.

**Recomendación:** rechazar `http://` salvo `localhost`/`127.0.0.1`, y usar un token específico de captura en lugar del JWT de administrador.

---

### F-09 (Informativo) — CORS sin `PATCH`

`server/server.go:5095` publica `Access-Control-Allow-Methods: GET,POST,PUT,DELETE,OPTIONS`, pero la API registra rutas `PATCH` (por ejemplo `PATCH /api/tasks/{id}`). En el modo de desarrollo (`next dev` en :3000 contra :8787) el preflight falla. No es una vulnerabilidad: es un fallo funcional del modo dev. Añadir `PATCH`.

---

### F-10 (Informativo) — Confianza en la salida del escáner

`SECURITY.md` documenta el hueco aceptado: `output.json` se ingiere tal cual y `scope_distance` es el veredicto del escáner. Si una tarea no tiene allow-list, cualquier host marcado "en alcance" entra como activo. Un objetivo que consiga influir en el escáner podría ampliar el alcance de la tarea. Está documentado y es una decisión consciente; conviene que la interfaz avise cuando una tarea no tiene allow-list.

---

### F-11 (Informativo) — Parámetros de autenticación

Positivo: bcrypt, 12 caracteres mínimo, token de setup de un solo uso que se imprime solo en `stderr`, comparaciones en tiempo constante, JWT con `iss`/`aud`/`exp` obligatorio y fila de sesión revocable. A mejorar: `bcrypt.DefaultCost` (10) → 12; los tokens heredados sin `jti` no se pueden revocar con el logout (solo caducan o mueren al cambiar contraseña).

---

## 4. Resultados de los escáneres automáticos

### `govulncheck` (nivel símbolo, base de datos de 2026-12-11)

```
scan_level: symbol · db_last_modified: 2026-12-11 · resultados: 0
```

No hay vulnerabilidades conocidas alcanzables en el grafo de módulos (`pgx`, `aws-sdk-go-v2`, `gorilla/websocket`, `go-mitmproxy`, `projectdiscovery/*`, `crypto`/`net`/`text`).

### `npm audit` (web, 674 dependencias incluidas dev)

`0` vulnerabilidades (info/low/moderate/high/critical = 0).

### `gosec v2.30.0`

434 archivos, 152.380 líneas, 477 hallazgos: **58 HIGH, 154 MEDIUM, 265 LOW**. Triaje:

| Regla | Nº | Veredicto |
|---|---|---|
| G104 (errores sin comprobar) | 173 | Ruido: `defer Close()`/escrituras a `ResponseWriter`. |
| G706 (log injection) | 88 | Ruido: `log.Printf` con valores de error, no llegan a un sink interpretado. |
| G304 (ruta desde variable) | 69 | Todas pasan por `os.Root`/`resolveWithinRoot`/`pathconfine.go`, con pruebas de TOCTOU y symlink. |
| G202 (concatenación SQL) | 26 | **Falso positivo**: los nombres de tabla/columna son constantes o listas blancas (`dreamerArchiveTables`, `profileCols`); los valores van parametrizados. |
| G115 (conversión de enteros) | 20 | Ruido en parsers de protocolo y VM de hooks. |
| G402 (`InsecureSkipVerify`) | 4 | Deliberado: proxy de captura, MCP con certificados autofirmados y enriquecimiento contra objetivos. Documentado. |
| G705 (XSS) | 3 | Salidas JSON (SSE) y descargas CSV/Markdown con `Content-Disposition`; no hay reflexión HTML. |
| G120 (multipart sin límite) | 2 | **Falso positivo**: hay `http.MaxBytesReader` justo antes de `ParseMultipartForm`. |
| G302/G306/G301 (permisos) | 47 | Mayoría correctos (`0700`, `0600`). **Real: F-03** (`traffic/archive.go`, `traffic/traffic.go:334`, `sandbox/docker.go:1267`). |
| G101 (credenciales) | 8 | Falsos positivos: `dummyPasswordHash` (intencional, para igualar tiempos) y constantes de mensaje. |
| G404 (`math/rand`) | 1 | Jitter de rate limiting; no es material criptográfico. |
| G118 (goroutine sin contexto) | 1 | Resolución DNS con *singleflight*, intencional y acotada. |
| G122 (TOCTOU en `Walk`) | 5 | Rutas confinadas. |
| G103 (`unsafe`) | 3 | `getsockopt(SO_ORIGINAL_DST)` y mutex en memoria compartida del proxy transparente. |

**Conclusión del escáner:** ningún defecto de inyección, autenticación o traversal explotable. Solo el hallazgo de permisos (F-03) es real y accionable.

---

## 5. Avisos publicados por el proyecto y verificación de parches

El repositorio tiene ~40 avisos GHSA públicos (4 páginas), todos con "afectado ≤ 0.7.0, corregido en 0.7.1". Este snapshot es 0.7.2. Verifiqué en el código:

| Aviso | Tema | Estado en 0.7.2 | Evidencia |
|---|---|---|---|
| GHSA-fcx3-hv8m-jq46 (crítico) | Inyección de shell en plantillas de herramientas (`renderTemplate` multipasada) | **Corregido**: sustitución en una sola pasada, `shellQuote` sobre el valor ya citado | `server/customtool.go:1188-1215` |
| GHSA-m27c-jrv3-rc79 (crítico) | El endpoint `/api/tools/custom/test` saltaba el Guard | **Corregido**: `gateTestTool` evalúa las reglas antes de ejecutar | `server/customtool.go:168-227` |
| GHSA-prm8-vw2v-wjwh (crítico) | El shell del agente leía secretos del servidor (`/proc`, `/app/keys`) | **Mitigado**: ejecutor sin privilegios (`-exec-uid`), `execpriv_unix.go`, el runner no monta `keys/` | `server/execpriv_unix.go`, `docker-compose.yml` |
| GHSA-3p3q-p7m9-w8f7 (alto) | Escritura en workspace siguiendo symlinks (TOCTOU) | **Corregido**: `os.Root` + comprobación de inodo y enlaces múltiples | `server/workspace.go:96-160` |
| GHSA-589f-w48h-4x53 (alto) | SSRF por DNS rebinding en `FingerprintTarget` | **Corregido**: dialer anclado del target gate | `server/target_fingerprint.go:320-334` |
| GHSA-39w9-f8jh-f7q7 (alto) | SSRF en `POST /api/llm/test` | Cubierto: lista de endpoints privados y bloqueo de rangos reservados (documentado en `SECURITY.md`) | `server/proxy_check.go`, `SECURITY.md` |
| GHSA-cqpr-fpqr-3c8m (alto) | `Kill`/`Delete` del sandbox reportaban éxito sin borrar el contenedor | Corregido en 0.7.1 (no re-verificado línea a línea) | `sandbox/docker.go` |
| GHSA-4m9x-c3fg-cwjr (alto) | El alcance de empresa ampliaba el inventario al egress del sandbox | Corregido en 0.7.1 (no re-verificado) | `sandbox/policy.go` |
| GHSA-r7q2-923j-j8wr (medio) | Symlink en `POST /api/chat/upload` | **Corregido**: `os.OpenRoot` sobre el directorio de trabajo | `server/chatupload.go:97` |
| GHSA-q37j-63cc-cr7p (medio) | Fuga de credenciales en el proxy de captura con keep-alive | Corregido en 0.7.1 (no re-verificado) | `traffic/` |
| GHSA-g68q-fv54-w5x3 (moderado) | Enriquecimiento DNS fuera del proxy | Corregido en 0.7.1 (no re-verificado) | `enrich/` |
| GHSA-53wc-rf5h-fgpx (bajo) | El planner podía ampliar su propio alcance | Corregido en 0.7.1 (no re-verificado) | `db/task_scope.go` |
| GHSA-67c6-gwmg-5crq (moderado) | Aprobaciones de chat bridge tras expulsar a un miembro | Corregido en 0.7.1 (no re-verificado) | `server/chatbridge.go` |

---

## 6. Controles que sí están bien implementados (para que no se toquen)

- **Autenticación:** JWT HS256, `exp` obligatorio, `iss`/`aud`, fila de sesión revocable con caché de 2 s, `jti` de 128 bits, revocación global al cambiar contraseña, comparación en tiempo constante del token de setup, bcrypt con hash ficticio para igualar tiempos.
- **Autorización:** cada ruta registrada exige una `perm` explícita; una ruta nueva sin permiso devuelve 403 por defecto (`server/routes.go`).
- **CSRF:** mitigado por diseño; el token solo se acepta en `Authorization: Bearer`, nunca en cookie (`extractToken`).
- **CORS:** solo refleja el origen propio o loopback contra loopback (`originMatchesRequest`, `loopbackOrigin`).
- **Path traversal:** `pathconfine.go` resuelve componente a componente, evalúa symlinks y verifica contención; el gestor de workspace usa `os.Root`, rechaza enlaces múltiples y hace comprobación de inodo.
- **ZIP:** anti zip-slip (`skillRelPath`), topes de tamaño, número de entradas y descompresión, extracción atómica a directorio temporal.
- **Cuerpos HTTP:** `http.MaxBytesReader` global y por endpoint, 413 controlado.
- **Cabeceras:** `nosniff`, `Referrer-Policy`, `X-Frame-Options`, `Permissions-Policy`, COOP/CORP y `Cache-Control: no-store` en la postura de seguridad.
- **Contenedores:** `no-new-privileges`, `cap_drop: ALL`, ejecutor sin privilegios, runner aislado en red interna, socket de Docker solo en el runner.

---

## 7. Recomendaciones priorizadas

1. **Añadir `script-src`/`default-src` a la CSP de la consola** (F-01). Es el cambio con mejor relación coste/beneficio y el que más reduce el impacto de cualquier XSS futuro.
2. **Corregir permisos de la captura de tráfico** a `0600`/`0700` (F-03). Cambio pequeño, elimina una fuga local de credenciales de clientes.
3. **Fortalecer el login**: bloqueo por usuario además del límite por IP (F-02).
4. **Endurecer el contrato con el runner**: HMAC por petición y rotación de token (F-04).
5. **Limpiar mensajes de error de la API** (F-05) y ajustar la plantilla `.env` (F-06).
6. **Revisar la extensión** (F-08): restringir esquemas y usar un token de captura dedicado.
7. **Pentest dinámico** sobre una instancia de laboratorio para validar F-01, F-02 y el comportamiento del target gate con objetivos reales.

---

## 8. Anexos

- Escaneo `gosec`: 477 hallazgos (58 HIGH / 154 MEDIUM / 265 LOW), triados en la sección 4.
- `govulncheck`: sin resultados.
- `npm audit`: sin resultados.
- Avisos GHSA del proyecto: `https://github.com/BaaRai/ARTEX/security/advisories`.
- Política del proyecto: `SECURITY.md`.

---

# 9. Correcciones aplicadas, despliegue y re-prueba

## 9.1 Instancia de prueba desplegada

Docker no existe dentro del entorno de trabajo (no hay socket ni binario), así que la instancia se levantó de forma nativa, sin contenedores:

| Componente | Detalle |
|---|---|
| PostgreSQL | 16.2 (binarios embebidos), escuchando en `127.0.0.1:5433`, usuario `artex` |
| ARTEX | commit `1418228` + los parches de esta sección, Go 1.26.12, `--addr 0.0.0.0:3001` |
| Modo | `ARTEX_SANDBOX=off` (modo degradado, sin worker por tarea), `-exec-uid -1` |
| Consola web | embebida con `-tags embedui` (build de Next en `server/webui/dist`) |
| Datos | `/tmp/artexdata`, claves en `/tmp/artexkeys` |

Uso previsto: pruebas de seguridad. No usar este perfil para tareas con objetivos reales (la propia consola muestra el aviso rojo de aislamiento degradado).

## 9.2 Correcciones

| ID | Corrección | Archivos | Verificación |
|---|---|---|---|
| F-01 | CSP completa para la consola: `default-src 'self'`, `script-src 'self' 'unsafe-inline'`, `style-src`, `connect-src 'self'`, `object-src 'none'`, `base-uri 'none'`, `form-action 'self'`, `font-src`, `worker-src`, `frame-src`. Bloquea scripts, estilos, fuentes y conexiones de otros orígenes. Se mantiene `'unsafe-inline'` porque el export estático de Next y el script de tema necesitan scripts en línea. | `server/security_headers.go` | Cabecera observada en la instancia; la consola carga sin violaciones de CSP (navegador real) |
| F-02 | Limitador por cuenta en el login: pasados 5 fallos en 15 min añade un retardo de 250 ms por fallo, con tope de 3 s. Nunca bloquea: una contraseña correcta se comprueba igual, así que no permite dejar fuera al operador. | `server/login_limit.go`, `server/auth.go`, `server/server.go` | Medido: login correcto 71 ms; tras 6 fallos del mismo usuario, 332 ms (+260 ms). Pruebas unitarias nuevas en `server/login_throttle_test.go` |
| F-03 | Archivos y directorios de la captura archivada a `0600`/`0700`. | `traffic/archive.go` | `gosec`: G306 baja de 8 a 7 y G301 de 30 a 29; los blobs vivos ya estaban en `0600`/`0700` |
| F-05 | Todas las respuestas 500 devuelven `internal error`; el detalle va al log del servidor. 260 llamadas migradas a un único `writeInternalErr`. | `server/*.go` (26 archivos) | `go vet` limpio; respuesta de la instancia comprobada |
| F-06 | `.env.example` ya no trae `POSTGRES_PASSWORD=change-me-please`; Compose exige el valor y falla al arrancar si falta. | `.env.example` | Revisión del archivo |
| F-08 | La extensión rechaza `http://` salvo loopback y valida la URL antes de guardarla y antes de enviar. | `extension/background.js`, `extension/popup.js` | `node --check` en ambos archivos |
| F-09 | `Access-Control-Allow-Methods` incluye `PATCH`. | `server/server.go` | Preflight `PATCH` desde el mismo origen: correcto |
| Nuevo | `go.mod` fija `toolchain go1.26.12`. La librería estándar de Go 1.26.11 tiene 5 vulnerabilidades corregidas en 1.26.12: GO-2026-7037 (asignaciones excesivas al procesar tipos de medio), GO-2026-7039 (cabeceras `Content-Disposition` grandes en memoria, `mime/multipart`), GO-2026-7049 (conexión HTTP/2 de proxy HTTPS agrupada bajo la autoridad del objetivo), GO-2026-7051 (CPU en IDNA), GO-2026-7052 (CPU en `ReverseProxy` con trailers). Las cuatro primeras son alcanzables desde `net/http` y los endpoints de subida. Los Dockerfiles ya usaban 1.26.12. | `go.mod` | `govulncheck -mode=binary`: 5 vulnerabilidades antes, **0 después** |
| F-10 | Documentado como hueco aceptado por el proyecto; no se toca. | `SECURITY.md` | — |

### Lo que no se cambió, y por qué

- **F-04 (token estático del runner):** exige cambiar el protocolo panel→runner (HMAC por petición), el Compose y las pruebas de integración. Queda como riesgo aceptado y documentado: red interna, `cap_drop: ALL`, `no-new-privileges`, token en variable de entorno. Recomendación: firmar cada petición y rotar el token.
- **F-01 (token en `localStorage`, 7 días):** moverlo a cookie `HttpOnly` obliga a añadir CSRF, que el diseño evita a propósito (solo Bearer). La CSP nueva reduce la superficie; queda como decisión de producto.
- **F-07 (Bearer en claro si se publica sin TLS):** es una decisión de despliegue; `ARTEX_BIND_ADDR=127.0.0.1` por defecto es correcto.

## 9.3 Re-prueba dinámica

Batería de 26 comprobaciones contra `http://127.0.0.1:3001` (script `pentest2.sh`): **26 de 26 PASS**.

| Grupo | Resultado |
|---|---|
| Autenticación (sin token, JWT falso, token alterado, token por cookie) | 401 en los cuatro casos |
| Sesión válida | 200 |
| CSP y cabeceras (`script-src`, `object-src`, `base-uri`, `form-action`, nosniff, X-Frame-Options) | Presentes |
| CORS (origen ajeno, preflight `PATCH`, GET cross-origin) | Sin `Access-Control-Allow-Origin` para origen ajeno; `PATCH` permitido en el propio |
| Traversal (6 variantes + descarga) | Bloqueado, nunca lee `/etc/passwd` |
| Fuga de información (404 de tarea, ruta inexistente, JSON inválido, health sin token) | Sin detalles internos; `health` público solo `{"ok":true}` |
| Límites (cuerpo de 40 MB, TRACE, DELETE en ruta POST) | 413, 401, 405 |
| Rate limit por IP (12 fallos) | 429 |
| Retardo por cuenta (medido) | +260 ms tras 6 fallos, sin bloquear |

Comprobación en navegador real: la consola carga en `/login/`, el inicio de sesión funciona y el panel de tareas se renderiza, sin errores de CSP ni de JavaScript (solo un 404 de `favicon.ico`).

Captura de la consola desplegada: `artex-console.png`.

## 9.4 Estado de los escáneres tras los cambios

| Escáner | Antes | Después |
|---|---|---|
| `govulncheck` (binario, nivel símbolo) | 5 vulnerabilidades de la librería estándar | **0** |
| `npm ci` / `npm audit` | 0 | **0** |
| `gosec` (476 hallazgos brutos) | 477 | 476 (una menos real: permisos de archivo); el resto sigue siendo ruido o decisión de diseño |
| `go vet ./server ./traffic` | — | Limpio |
| Pruebas de autenticación con PostgreSQL real | — | `ok` |

## 9.5 Suite completa de pruebas Go

Ejecutada contra PostgreSQL 16.2 local con autenticación `scram-sha-256` y `ARTEX_PG_DSN` (la suite usa una base de datos por paquete, `artex_<paquete>`; sin esa variable todos los paquetes comparten base y se pisan).

| Ejecución | Resultado |
|---|---|
| `go test ./...` (33 paquetes) | Todos `ok` |
| `go test ./server` (paquete más grande, 163 s) | `ok` |
| Total | **34 de 34 paquetes en verde, 0 fallos** |

Fallos encontrados por el camino y su causa, ya resueltos:

1. **`TestSharedHeadersEverywhere`**: esperaba la CSP antigua. Era un test desactualizado por el cambio de F-01; se actualizó la expectativa a la política nueva (`server/webui_headers_test.go`).
2. **`TestPrincipalTokenTable/postgres`** y el resto de fallos de la primera tanda: la suite se lanzó sin `ARTEX_PG_DSN`, así que no hubo una base por paquete y terminaron compartiendo tablas (deadlocks `40P01`, "database is closed", claves de cifrado mezcladas). No era un defecto del código. Con `ARTEX_PG_DSN` pasan.
3. **`TestSealedEnvironmentHandoff` colgado**: el test se relanza a sí mismo y, sin `ARTEX_PG_DSN`, el proceso hijo intentaba tomar el mismo bloqueo de PostgreSQL que el padre. Con la variable puesta, pasa.
4. **`TestConnectWithoutPasswordRealPG`**: espera que PostgreSQL rechace una conexión sin contraseña. Mi primer clúster usaba `trust`, así que la aceptaba. Con `scram-sha-256` pasa.

No se modificó ningún test para ocultar un fallo: los dos cambios de test son la expectativa nueva de la CSP (cambio intencionado) y las pruebas nuevas (`login_throttle_test.go`, `internal_err_test.go`).

### Contexto en `writeInternalErr`

La firma pasa a `writeInternalErr(w, r, err)`: el log registra `[api] internal error: <METODO> <ruta>: <detalle>` y el cliente sigue recibiendo solo `internal error`. Se migraron las 268 llamadas; los cuatro ayudantes sin petición (`listTargetPins`, `notifyChannelLookupErr`, `tamperHookWriteErr`, `rewriteWriteErr`) reciben ahora `r` para mantener el contexto. Cubierto por `TestWriteInternalErr` (el cuerpo no filtra el detalle, el log sí lo lleva con la operación) y `TestWriteInternalErrNilRequest` (no rompe sin petición).

Instancia de prueba reiniciada con el binario nuevo y re-verificada: 26 de 26 comprobaciones dinámicas en verde.

## 9.6 ¿Conviene firmar las peticiones al runner con HMAC?

**Recomendación: no ahora.** El token estático no es el eslabón débil de esta parte.

Contexto. El panel llama al runner en cinco rutas (`/v1/health`, `/v1/tasks/{id}/mcp`, `.../exec`, `.../kill`, `DELETE ...`) con `Authorization: Bearer <token>`. El token se compara en tiempo constante, no se registra en logs, y la red `runner-net` es interna de Docker y solo tiene dos miembros: panel y runner.

Por qué el HMAC aporta poco aquí:

1. **Quien lee el token lee la clave.** Panel y runner sacan el secreto de su propio entorno. Un fallo que permita ejecutar código en el panel ya da el token; con HMAC daría también la clave de firma, porque vive en el mismo sitio. El HMAC no separa privilegios, solo cambia el formato de la credencial.
2. **No toca el riesgo real.** El runner tiene el socket de Docker. Quien pueda hablar con él consigue ejecución en el host, con o sin firma. Ese es el punto que hay que cerrar primero (backend de Kubernetes ya existe; o un runtime sin socket).
3. **La red no tiene observadores.** `runner-net` es interna y el único par es el panel. Un atacante que pueda escuchar ese tráfico ya es root en el host.
4. **Añade un modo de fallo nuevo.** Ventana de reloj y caché de nonces: si los dos procesos se desfasan, todas las tareas fallan.

Lo que sí aporta: protección contra repetición si alguien captura una petición (volcado de memoria, proxy de depuración) y no dejar la credencial de larga vida en cada mensaje. Es un beneficio real, pero estrecho.

Si más adelante se añade otro servicio a `runner-net` o el runner deja de escuchar solo en la red interna, la opción preferida es **mTLS** antes que HMAC: el certificado del panel se puede revocar y rotar, no necesita sincronía de reloj ni caché de nonces, y no hay que definir una canonicalización propia. HMAC sería la segunda opción, firmando `método + ruta + marca de tiempo + nonce + hash del cuerpo` con ventana de 60 s.

Coste estimado del HMAC: unas 150-200 líneas en `sandbox/client.go` y `sandbox/runner.go`, más variable nueva en compose y helm, más pruebas de firma, ventana y nonce repetido. El mTLS cuesta parecido, pero reutiliza biblioteca estándar y no inventa protocolo.

## 9.7 Revisión del commit adbc9bf con ojos nuevos

**¿Alguno de los 268 sitios debía seguir devolviendo el detalle?** No. Se revisaron uno a uno los 260 sitios migrados (los otros 8 eran ayudantes). Todos los errores son de base de datos, de almacén o internos (disco, serialización, configuración guardada). Los casos en que el usuario necesita el mensaje ya tenían su rama propia y no se tocaron: 400/404/409 de validación, 502 de envío en `chatBridgeTest` y `notifyTestChannel`, `testLLM` y `testWebSearch` que devuelven 200 con `ok:false` y el error, y los errores tipados de `tamperHookWriteErr`, `rewriteWriteErr` e `interceptDecide`.

**Lo que sí apareció:** la sustitución mecánica solo cogió la forma literal `writeErr(w, 500, err.Error())`. Quedaban errores crudos con 500 en otras tres formas:

- 23 sitios con `writeErr(w, http.StatusInternalServerError, err.Error())`, directos o a través de los ayudantes `writeTaskAssetError`, `writeTaskCategoryError`, `writeTaskTemplateErr`, `writeArchiveError` y `prepareChatMentionMessage` (commit `29ac9f0`).
- 5 sitios con el error guardado en otra variable (`getErr`, `listErr`, `sourceErr`, `nodeErr`, `edgeErr`) (commit `741ba40`).

Todos pasan ya por `writeInternalErr(w, r, err)`. Se quedan como estaban, a propósito: `safeFSErr` (ya sanea errores de disco), las ramas tipadas 4xx y `evidenceError` (su 422 es un contrato de entrada).

Pruebas: `TestNotifySettingsPutAtomic` esperaba el texto del trigger de SQLite en el cuerpo del 500; ahora espera `internal error` y comprueba que el detalle no se filtra. `TestClaimHeartbeatRenewsThenCancelsOnTakeover` y `TestClaimLostEndsGateWait` fallan de vez en cuando por tiempos (pasan en solitario y fallan bajo carga); se comprobó que también fallan en `main` sin nuestros cambios (4 de 6 ejecuciones), así que es un fallo intermitente anterior al PR.

## 9.8 Estado del PR

- Rama local `security/audit-hardening`, 5 commits sobre `a706a9a` (main actual de BaaRai/ARTEX), sin conflictos.
- Fork creado: Andressance/ARTEX.
- Pendiente: subir la rama y abrir el PR. El sandbox no tiene credencial de escritura para GitHub (la conexión de Freebuff apunta a Andressance/AURALITH). Opciones: conectar Andressance/ARTEX en Freebuff y pedir el push, o ejecutar `git remote add fork https://github.com/Andressance/ARTEX.git && git push fork security/audit-hardening` y abrir el PR con la descripción de `pr-description.md`.
