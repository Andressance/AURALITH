<div align="center">
  <img src="apps/web/public/auralith-logo.svg" width="430" alt="Auralith — Your music. Your rules.">
  <br>
  <img src="docs/media/auralith-wave.svg" width="360" alt="Equalizador animado">
  <h3>Tu música. Tu servidor. Tus reglas.</h3>
  <p>Tu biblioteca musical, alojada por ti y diseñada para crecer sin perder el control.</p>
  <p><strong>Idioma / Language:</strong> <a href="#english">🇬🇧 English</a> · <a href="#espanol">🇪🇸 Español</a></p>
  <p>
    <a href="#quick-start">Empezar</a> ·
    <a href="#arquitectura-de-un-vistazo">Arquitectura</a> ·
    <a href="#seguridad-ligera-por-diseño">Seguridad</a> ·
    <a href="#26-roadmap">Roadmap</a>
  </p>
  <sub>SELF-HOSTED · OPEN SOURCE · PRIVACY FIRST · MODULAR</sub>
</div>

<br>

> **Ahora:** MVP personal, ligero y autoalojado. **Visión:** una red musical federada, sin servidor central obligatorio.
> La federación permite emparejar y moderar instancias, conectar amigos, compartir playlists privadas y descubrir playlists públicas. La búsqueda de canciones agrupa coincidencias de playlists públicas, muestra el origen y la latencia de respuesta, y permite reproducir sin suscribirse ni consultar bibliotecas privadas. El audio remoto se reproduce desde su origen con autorización; las pistas de playlists remotas también pueden descargarse cuando el dueño lo permite, con cuota y limpieza al revocar. Los jams federados sincronizan una playlist compartida con un amigo remoto. El autocompletado de géneros con MusicBrainz es opcional y está desactivado por defecto.

<a id="english"></a>

## English

AURALITH is a self-hosted, open-source platform for storing and playing a personal music library. The current MVP focuses on one owner: secure login, private MP3/FLAC uploads, metadata extraction, playlists, favorites, HTTP Range playback, SQLite backups/restores, and Docker deployment.

### Quick start

Requirements: Docker Compose.

```bash
AURALITH_OWNER_PASSWORD="choose-a-secure-password" docker compose up --build
```

Open `http://localhost:8080`. The owner username defaults to `owner` and can be changed with `AURALITH_OWNER_USERNAME`.

The stack stores data in the `auralith-data` Docker volume. Backups and restores are available from `/api/backup` and `/api/restore` for the SQLite deployment.

### Providers

The backend is not coupled to Supabase or to a local installation:

- Set `AURALITH_DB_URL` to any SQLAlchemy-compatible PostgreSQL or SQLite URL.
- Set `AURALITH_STORAGE_PROVIDER=local` for filesystem storage.
- Set `AURALITH_STORAGE_PROVIDER=supabase` and provide `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, and `SUPABASE_STORAGE_BUCKET` for Supabase Storage. `SUPABASE_SERVICE_ROLE_KEY` remains accepted only as deprecated compatibility.
- Set `AURALITH_STORAGE_PROVIDER=gdrive` with `AURALITH_GDRIVE_CLIENT_ID`, `AURALITH_GDRIVE_CLIENT_SECRET`, `AURALITH_GDRIVE_REFRESH_TOKEN`, and `AURALITH_GDRIVE_FOLDER_ID` to keep audio and artwork in a folder of your own Google Drive. Playback streams with HTTP Range, so seeking works without copying files to the server. The ZIP backup only covers SQLite plus local storage.
- Set `AURALITH_STORAGE_PROVIDERS` to a JSON list such as `[{"type":"neon"},{"type":"supabase"}]` to run several backends at once: reads try them in turn, so one dead or full backend does not break playback. `AURALITH_STORAGE_MODE` chooses what writes do: `mirror` (default) copies every song to every backend, `failover` keeps it on the first backend that accepts, and `balance` splits the library between the backends holding the fewest songs so two quotas share storage and playback bandwidth instead of both holding every file. The owner can switch between copies and a split in Profile → Storage; the choice is stored in the database and survives restarts, while `AURALITH_STORAGE_MODE` is only the initial default.
- When a backend can sign URLs (Neon's S3 endpoint and Supabase Storage both can), `GET /api/tracks/{id}/stream` answers `302` to a time-limited storage URL, so the browser downloads the audio straight from the backend and the server spends no playback bandwidth. The HMAC signature on the stream link is still required. If no backend can sign the file (local disk, Google Drive, an exhausted quota), the API streams it itself as before; `AURALITH_STORAGE_REDIRECTS=false` always keeps that proxy path.
- Set `AURALITH_DB_STANDBY_URL` to a second PostgreSQL to mirror the whole database into a standby: rows are inserted, updated and deleted to match, on a timer and from `POST /api/maintenance/db/sync`. Failover is automatic: when the primary does not answer at startup (an exhausted quota rejects every connection), the migrations run on the standby and the API starts on it, so the deploy and the service stay up. The choice is remembered in the standby until `DELETE /api/maintenance/db/failover`, and `GET /api/maintenance/db/failover` reports it. Audio is not copied there; that is the storage layer.
- Supabase PostgreSQL uses a regular PostgreSQL `AURALITH_DB_URL`; an optional adapter can later enable Supabase-specific features without changing the API modules.

### MVP scope

- Owner-managed multi-user accounts, invitations, and account activation
- Password authentication with Argon2 and HTTP-only sessions
- MP3 and FLAC uploads
- Mutagen metadata extraction
- Album artwork normalized to WebP thumbnails up to 512 px
- Private, per-user library isolation
- Range-based audio streaming
- Playlists and favorites
- Playlist sharing with viewer and editor roles
- Jams: synchronized listening rooms with a shared queue
- Per-account listening statistics, an editable visual dashboard and a yearly wrapped summary
- ZIP backup and SQLite restore
- Docker Compose deployment

This is the complete V1 feature set. V1.5 local friends are implemented: requests, acceptance, removal, blocking and sharing playlists with friends through the existing playlist shares. V2 federation includes instance identity, discovery, owner-approved pairing, signed requests, instance blocking, remote friends, public and private remote playlists, deduplicated search over public playlists, sharing one track or one album, remote profiles with per-account privacy switches, authorized remote audio, opt-in read-only remote libraries, playlist-scoped federated jams and quota-limited offline copies of remote playlist tracks behind `AURALITH_FEDERATION_ENABLED` (off by default).

### Neon database and storage

Neon can provide both PostgreSQL and S3-compatible object storage:

- Neon PostgreSQL: set `AURALITH_DB_URL` to the Neon PostgreSQL connection string.
- Neon Object Storage: set `AURALITH_STORAGE_PROVIDER=neon`.
- Set `NEON_URL` to the S3-compatible endpoint or `NEON_STORAGE_ENDPOINT`.
- Set `NEON_STORAGE_BUCKET=music`.
- Set `NEON_ACCESS_KEY_ID` and `NEON_SECRET_ACCESS_KEY`.

The Neon Storage connection panel may show standard AWS names instead:

- `AWS_ENDPOINT_URL_S3`
- `AWS_ACCESS_KEY_ID`
- `AWS_SECRET_ACCESS_KEY`
- `AWS_REGION`
- `AWS_BUCKET_NAME`
- `AWS_SESSION_TOKEN` if the object-storage provider issues temporary credentials

Use `AURALITH_STORAGE_PROVIDER=neon`; configure either the `NEON_*` names or these AWS-compatible names in Render. Do not expose the credentials in Vercel or in `VITE_*` variables.

Alternatively, use `AURALITH_STORAGE_PROVIDER=supabase` with Supabase Storage variables.

### Deployment

#### Supabase + Render

1. Create a PostgreSQL database in Supabase and configure `AURALITH_DB_URL` with the PostgreSQL connection string.
   - On Render, prefer the Supabase IPv4-compatible **Session pooler** string on port `5432` (the transaction pooler on `6543` is also IPv4, but session mode keeps the statements the migrations need).
   - Copy the host from the **Connect** dialog: `aws-<n>` is a cluster index, not part of the region, and `aws-0` is not a safe default (it answers `tenant/user ... not found`). If the project is not on the configured index, the API probes the other indexes at startup.
   - Avoid the direct connection on port `5432` (`db.<ref>.supabase.co`): it is IPv6-only on the free plan and Render has no IPv6.
   - The SQLAlchemy URL should use `postgresql+psycopg://` and include `sslmode=require` when supported.
2. Apply `supabase/migrations/202611230001_initial.sql`. On PostgreSQL the API's migrations then enable and force RLS on every public table and revoke `anon`, `authenticated` and `PUBLIC`; if you manage SQL by hand, also apply `supabase/migrations/202612080001_enable_rls_all_public_tables.sql` after the schema exists and after any change that adds tables, and `supabase/migrations/202612140001_lock_public_sequences_and_routines.sql` to cover sequences, functions and the default privileges owned by `supabase_admin`.
3. Create a private Supabase Storage bucket named `music`.
4. Deploy `apps/api` to Render using `render.yaml` or the Dockerfile.
5. Set `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `SUPABASE_STORAGE_BUCKET`, `AURALITH_OWNER_PASSWORD`, `AURALITH_CORS_ORIGINS=https://<your-vercel-app>.vercel.app`, and `AURALITH_COOKIE_SAMESITE=none`.
6. Deploy `apps/web` on Vercel and set `VITE_API_URL=https://<your-render-service>.onrender.com`.
7. Never expose `SUPABASE_SECRET_KEY` to the frontend.

For Render, use a **Web Service** with:

- **Root Directory:** leave it blank.
- **Language/Environment:** Docker.
- **Dockerfile Path:** `apps/api/Dockerfile`.
- **Docker Build Context Directory:** `.`
- **Health Check Path:** `/api/health`.

Do not select `apps/api` as the root directory. The Docker build needs the repository root to copy `pyproject.toml` and the `apps` package.

#### Local Docker

```bash
cp .env.example .env
AURALITH_OWNER_PASSWORD="change-this-password" docker compose up --build
```

Open `http://localhost:8080`. The SQLite database and music files are stored in the `auralith-data` Docker volume.

## Arquitectura de un vistazo

### MVP actual · modular y ligero

La aplicación mantiene una API monolítica modular y permite elegir proveedores de base de datos y almacenamiento. El diagrama muestra los componentes y opciones del MVP; no implica que todos los proveedores estén activos a la vez.

```mermaid
flowchart LR
    U[Persona usuaria] -->|HTTPS / HTTP| W[Web · Svelte 5 + Vite]
    W -->|API + sesión| A[API · FastAPI]
    A --> D[(SQLAlchemy<br/>SQLite o PostgreSQL)]
    A --> S{Abstracción<br/>de almacenamiento}
    S --> L[Disco local]
    S --> O[Object storage<br/>compatible]
    A --> M[Metadata<br/>Mutagen]
```

### Visión V2 · federación sin replicar audio

Cada instancia conserva su biblioteca y sus archivos. La federación intercambia identidad, metadatos y permisos; el audio se solicita al servidor de origen solo durante la reproducción autorizada.

```mermaid
flowchart LR
    subgraph A["Instancia A · origen"]
        UA[Persona A]
        MA[Identidad + metadata]
        FA[(Audio de A)]
        UA --> MA
    end
    subgraph B["Instancia B · quien escucha"]
        UB[Persona B]
        MB[Identidad + metadata remota]
        UB --> MB
    end
    MA <-->|Identidad · permisos · solicitudes autenticadas| MB
    MB -->|Autorización temporal para reproducir| MA
    FA -.->|Stream autorizado · sin copia permanente| UB
```

> **La federación es una dirección futura.** Autenticación entre instancias, permisos remotos y streaming federado deben diseñarse e implementarse antes de habilitar este flujo.

### Evolución de almacenamiento · nube secundaria

Google Drive y Dropbox se contemplan como **almacenamiento frío opcional**, no como requisito ni como proveedor activo del MVP. La biblioteca y sus metadatos seguirían disponibles en la base principal; el audio archivado podría recuperarse bajo demanda y usar una caché local limitada, aceptando una primera reproducción más lenta.

```mermaid
flowchart LR
    A[API Auralith] --> P[(Almacenamiento principal)]
    A -. lectura bajo demanda .-> C[Drive / Dropbox]
    C -. recuperación controlada .-> K[Caché temporal limitada]
    K --> R[Reproductor]
```

La integración requerirá autorización OAuth del propietario, límites de cuota, manejo seguro de tokens y pruebas de streaming/rangos. No se almacenarán credenciales en el frontend ni se sincronizarán copias automáticamente.

---

<a id="espanol"></a>

## Español

## 1. Visión del proyecto

AURALITH es una plataforma de streaming musical personal, self-hosted y open source, que permite almacenar, organizar, importar y reproducir música desde una biblioteca propia.

La plataforma busca ofrecer una experiencia similar a los servicios comerciales de streaming, pero sin depender de suscripciones, algoritmos propietarios ni plataformas centralizadas.

Cada instalación pertenece a una persona que administra su instancia y puede invitar a familiares o amigos de confianza. En el MVP actual, las canciones forman un catálogo compartido dentro de la instancia; los perfiles, playlists, favoritos y canciones ocultas son por cuenta.

El objetivo inicial es ofrecer a un grupo pequeño cuentas independientes, reproducción fluida y una experiencia moderna tanto en ordenador como en móvil. La privacidad de bibliotecas separadas sigue siendo una posible evolución, no el comportamiento actual del catálogo.

La plataforma debe ser modular, segura, extensible y preparada para evolucionar hacia funcionalidades sociales descentralizadas en futuras versiones.

### Principios fundamentales

- **Self-hosted:** cada usuario puede alojar su propia instancia.
- **Privacy-first:** la privacidad es la configuración predeterminada.
- **Multi-user:** una instancia puede tener varios usuarios.
- **Open source:** código abierto y posibilidad de modificarlo.
- **Modular:** componentes independientes con interfaces claras.
- **Provider-agnostic:** integraciones sustituibles.
- **Security by design:** seguridad desde la arquitectura inicial.
- **Mobile-first:** experiencia optimizada para móvil.
- **Efficient:** infraestructura ligera y uso eficiente de recursos.
- **Extensible:** preparada para incorporar nuevas funcionalidades.
- **No central dependency:** el funcionamiento principal no depende de un servidor central del proyecto.

---

# 2. Alcance del proyecto

El proyecto se dividirá en versiones para evitar construir funcionalidades complejas antes de tener una aplicación funcional.

## V1 — Personal Music Cloud

La primera versión estará enfocada en crear una plataforma musical completamente funcional para uso personal y para compartir una instancia con familiares y amigos.

La prioridad será que la aplicación funcione perfectamente antes de añadir funcionalidades sociales avanzadas.

### Objetivo de V1

Una persona instala y administra su instancia.

Puede crear cuentas para sus padres, amigos u otros usuarios de confianza.

Cada usuario invitado puede:

- Acceder a su propio perfil.
- Configurar su contraseña.
- Consultar y reproducir el catálogo compartido de la instancia.
- Subir música al catálogo de la instancia.
- Ocultar canciones de su propia vista.
- Crear playlists.
- Marcar favoritos.
- Importar playlists externas.
- Reproducir música.
- Utilizar la aplicación desde ordenador y móvil.
- Mantener su propia configuración y dashboard.

El propietario administra las invitaciones y cuentas, y puede eliminar canciones del catálogo compartido. Las playlists, favoritos y preferencias de canciones ocultas pertenecen a cada cuenta.

### Funcionalidades principales de V1

- Sistema de usuarios y autenticación.
- Gestión de instancias.
- Multiusuario.
- Creación y activación de cuentas.
- Sesiones persistentes y seguras.
- Dashboard personal.
- Catálogo musical compartido por instancia con preferencias por usuario.
- Subida de música.
- Extracción de metadatos.
- Gestión de artistas, álbumes, canciones y géneros.
- Portadas.
- Detección de duplicados.
- Búsqueda.
- Reproductor global.
- Cola de reproducción.
- Shuffle y repeat.
- Playlists.
- Favoritos.
- Importación de playlists mediante CSV.
- Integración con proveedores externos cuando sea posible.
- Matching de canciones importadas.
- PWA.
- Compatibilidad móvil.
- Compartición controlada de playlists.
- Configuración de instancia.
- Gestión de usuarios.
- Backup y restauración.
- Documentación de instalación y self-hosting.

---

## V2 — Social y descentralización

La segunda versión ampliará la plataforma hacia una experiencia social sin necesidad de una infraestructura centralizada.

El objetivo será permitir que usuarios de diferentes instancias de Personal Music Cloud puedan encontrarse, añadirse como amigos e interactuar.

Cada instalación seguirá siendo independiente.

### Funcionalidades previstas

- Sistema de amigos entre diferentes instancias.
- Identidad federada.
- Solicitudes de amistad remotas.
- Aceptación y rechazo de solicitudes.
- Eliminación de amigos.
- Bloqueo de usuarios.
- Perfiles públicos configurables.
- Compartición de playlists entre instancias.
- Compartición de canciones y álbumes.
- Gestión de permisos remotos.
- Descubrimiento de otras instancias.
- Comunicación segura entre servidores.
- API de federación.
- Firma y validación de solicitudes.
- Protección contra spam y abuso.
- Rate limiting.
- Control de privacidad para perfiles remotos.

### Identidad federada

Cada usuario podrá identificarse mediante una identidad única asociada a su instancia.

Ejemplo:

```text
@andres@music.example.com
@juan@music-server.net
@alice@personal-audio.org
```

Los usuarios podrán añadir amigos independientemente de dónde esté alojada su instancia.

La federación no requerirá una base de datos central que almacene todos los usuarios.

### Principio de federación

```text
Instancia A                       Instancia B
┌──────────────────┐             ┌──────────────────┐
│ Personal Music   │             │ Personal Music   │
│ Cloud            │             │ Cloud            │
│                  │             │                  │
│ Andrés           │◄───────────►│ Juan             │
│                  │             │                  │
│ Biblioteca       │             │ Biblioteca       │
│ privada          │             │ privada          │
└──────────────────┘             └──────────────────┘
```

La relación social no implica automáticamente acceso a las bibliotecas.

Cada usuario decide qué compartir.

---

# 3. Modelo de instancias

Cada instalación de Personal Music Cloud constituye una instancia independiente.

Una instancia puede estar alojada en:

- Un servidor personal.
- Un VPS.
- Un ordenador doméstico.
- Un NAS.
- Un servidor Docker en el futuro.

La instancia tendrá un propietario responsable de su administración.

## Modos de funcionamiento

### Personal

Una única persona utiliza la instancia.

### Private Multi-user

El propietario invita a otros usuarios.

El acceso estará limitado a las personas autorizadas.

El modo multiusuario será el principal objetivo de V1, ya que permitirá compartir la infraestructura con familiares y amigos.

---

# 4. Roles y permisos

## OWNER

Propietario de la instancia.

Puede:

- Gestionar la instancia.
- Crear usuarios.
- Invitar usuarios.
- Suspender usuarios.
- Eliminar usuarios.
- Gestionar roles.
- Configurar cuotas.
- Gestionar almacenamiento.
- Configurar integraciones globales.
- Configurar seguridad.
- Gestionar permisos de compartición.
- Gestionar backups.
- Configurar la instancia.

El OWNER no tendrá acceso automático a:

- Bibliotecas privadas.
- Playlists privadas.
- Favoritos privados.
- Historial privado.
- Estadísticas personales.
- Tokens de proveedores de otros usuarios.

## ADMIN

Administrador delegado.

Puede realizar las tareas administrativas que le conceda el propietario.

No tendrá acceso automático a los datos privados de otros usuarios.

## MEMBER

Usuario normal.

Puede:

- Gestionar su biblioteca.
- Subir música.
- Crear playlists.
- Gestionar favoritos.
- Importar playlists.
- Gestionar integraciones personales.
- Configurar su perfil.
- Configurar su dashboard.
- Compartir recursos explícitamente.

---

# 5. Sistema de cuentas

## Creación de usuarios

El administrador podrá crear usuarios desde el frontend.

Por ejemplo:

```text
Administración
    └── Usuarios
          └── Crear usuario
```

Datos iniciales:

- Username.
- Display name.
- Email opcional.
- Rol.
- Estado.
- Cuota de almacenamiento.

El usuario no tendrá que registrarse públicamente.

La creación de cuentas estará controlada por el administrador.

## Activación de cuenta

Las cuentas creadas por el administrador tendrán inicialmente el estado:

```text
PENDING_ACTIVATION
```

Cuando el usuario acceda por primera vez a su perfil:

1. Seleccionará su usuario.
2. La aplicación comprobará que la cuenta está pendiente de activación.
3. Se mostrará un formulario para establecer su contraseña.
4. El usuario establecerá su propia contraseña.
5. El backend almacenará únicamente el hash seguro de la contraseña.
6. La cuenta pasará a estado `ACTIVE`.
7. Se creará una sesión autenticada.

El administrador nunca conocerá ni podrá consultar la contraseña del usuario.

### Estados de cuenta

```text
PENDING_ACTIVATION
ACTIVE
SUSPENDED
DISABLED
DELETED
```

---

# 6. Autenticación y sesiones

## Selector de perfiles

La aplicación contará con una pantalla inicial para seleccionar el usuario.

```text
┌────────────────────────────────────────┐
│         PERSONAL MUSIC CLOUD          │
│                                      │
│          ¿Quién está escuchando?      │
│                                      │
│       [ Andrés ]    [ Mamá ]         │
│                                      │
│       [ Papá ]      [ Invitado ]     │
│                                      │
└────────────────────────────────────────┘
```

El selector de perfiles será una comodidad de UX, no un mecanismo de autenticación.

## Primer acceso

Cuando un usuario acceda por primera vez:

- Seleccionará su perfil.
- Establecerá su contraseña si su cuenta está pendiente.
- Iniciará sesión.
- La aplicación podrá recordar su sesión en ese dispositivo.

## Accesos posteriores

Cuando un usuario seleccione su perfil:

- Si existe una sesión válida, accederá directamente.
- Si la sesión ha expirado, deberá autenticarse.
- Si la sesión ha sido revocada, deberá iniciar sesión nuevamente.

## Sesiones

Las sesiones serán independientes por dispositivo.

Se podrá:

- Recordar el usuario.
- Mantener una sesión persistente.
- Cerrar sesión.
- Revocar sesiones.
- Cerrar todas las sesiones.
- Consultar dispositivos conectados.

La autenticación deberá utilizar mecanismos seguros de sesión, rotación de refresh tokens y revocación.

---

# 7. Dashboard personal

Cada usuario tendrá su propio dashboard.

El dashboard no será una vista compartida entre usuarios.

## Widgets posibles

- Welcome.
- Continue listening.
- Recently played.
- Favorites.
- Recent albums.
- Recent artists.
- Playlists.
- Recently added.
- Shared with me.
- Listening statistics.
- Friends.
- Recomendaciones futuras.

El dashboard será personalizable.

El usuario podrá decidir qué widgets mostrar y cómo organizarlos.

---

# 8. Biblioteca musical

Cada usuario tendrá una biblioteca independiente.

La biblioteca estará organizada mediante entidades lógicas, independientemente de cómo se almacenen físicamente los archivos.

## Entidades principales

### Artists

- ID.
- Nombre.
- Imagen.
- Metadata.
- Relaciones con álbumes y canciones.

### Albums

- ID.
- Nombre.
- Artista.
- Año.
- Portada.
- Metadata.

### Tracks

- ID.
- Título.
- Artista.
- Álbum.
- Duración.
- Géneros.
- Metadata.
- Identificadores externos.

### Track Files

- ID.
- Track ID.
- Storage provider.
- Storage key.
- Formato.
- Tamaño.
- Bitrate.
- Hash.
- Estado.

### Genres

- ID.
- Nombre.

## Formatos iniciales

- MP3.
- FLAC.
- M4A/AAC.
- WAV.
- OGG/Vorbis.
- Opus.

La arquitectura permitirá añadir nuevos formatos.

---

# 9. Subida e ingestión musical

El usuario podrá subir archivos musicales desde la aplicación.

## Flujo de ingestión

```text
Upload
   │
   ▼
Validation
   │
   ▼
Metadata Extraction
   │
   ▼
Normalization
   │
   ▼
Duplicate Detection
   │
   ▼
Cover Extraction
   │
   ▼
Storage
   │
   ▼
Library Registration
```

## Metadata

Se utilizará Mutagen para extraer metadata.

Se analizarán:

- Título.
- Artista.
- Álbum.
- Album artist.
- Año.
- Género.
- Track number.
- Disc number.
- Duración.
- Artwork.
- ISRC cuando esté disponible.

## Detección de duplicados

Se utilizarán diferentes mecanismos:

- SHA256 del archivo.
- ISRC.
- Normalización de metadata.
- Artista.
- Título.
- Duración.
- Album.

La detección de duplicados no deberá eliminar automáticamente versiones diferentes de una canción.

---

# 10. Sistema de almacenamiento

El almacenamiento será independiente del resto de módulos.

## Storage abstraction

```python
class StorageProvider:
    async def upload(self, file, key):
        ...

    async def delete(self, key):
        ...

    async def get_stream_url(self, key):
        ...

    async def get_metadata(self, key):
        ...
```

## Providers disponibles en el MVP

- Sistema de archivos local.
- Supabase Storage privado.
- Almacenamiento compatible con S3 (por ejemplo, Neon Storage).
- Google Drive (carpeta propia, OAuth con refresh token).

## Google Drive como almacenamiento

`AURALITH_STORAGE_PROVIDER=gdrive` guarda canciones y portadas en una carpeta de tu Drive, que pasa a ser el origen del streaming: no se copia nada al disco del servidor. La descarga usa `Range`, así que se puede buscar dentro de una canción sin bajar el archivo entero.

Puesta en marcha:

1. En Google Cloud Console crea un proyecto y activa **Google Drive API**.
2. Configura la pantalla de consentimiento (tipo *External*, con tu cuenta como usuario de prueba) y crea un **ID de cliente OAuth** de tipo *Aplicación de escritorio*.
3. Obtén un refresh token con el [OAuth 2.0 Playground](https://developers.google.com/oauthplayground): engranaje → *Use your own OAuth credentials*, autoriza `https://www.googleapis.com/auth/drive` y canjea el código por tokens.
4. Crea una carpeta en Drive y copia su ID del final de la URL (`https://drive.google.com/drive/folders/<ID>`).
5. Define `AURALITH_GDRIVE_CLIENT_ID`, `AURALITH_GDRIVE_CLIENT_SECRET`, `AURALITH_GDRIVE_REFRESH_TOKEN` y `AURALITH_GDRIVE_FOLDER_ID`.

Límites a tener en cuenta: se usa OAuth de usuario (una cuenta de servicio no tiene cuota propia y no puede subir a un Drive personal), el almacenamiento cuenta contra tu cuota de Drive, el refresh token puede revocarse desde tu cuenta y cada operación resuelve el nombre del archivo a un ID, que se cachea en memoria. La copia de seguridad ZIP sigue limitada a SQLite con almacenamiento local.

## Varios proveedores a la vez

`AURALITH_STORAGE_PROVIDERS` acepta una lista JSON y sustituye a `AURALITH_STORAGE_PROVIDER`:

```bash
AURALITH_STORAGE_PROVIDERS='[
  {"type": "gdrive", "refresh_token": "...", "folder_id": "..."},
  {"type": "gdrive", "refresh_token": "...", "folder_id": "..."},
  {"type": "neon"}
]'
```

- Las subidas se escriben en **todos** los backends; si uno falla, la subida termina bien mientras quede uno sano.
- Las lecturas prueban en orden y caen al siguiente cuando el primero está caído o no tiene el archivo; se recuerda cuál sirvió para no repetir la búsqueda.
- Los borrados se aplican en todos.

Cada entrada solo necesita `type`; los campos que omitas se leen de las variables propias del proveedor (`AURALITH_GDRIVE_*`, `SUPABASE_*`, `NEON_*`).

`AURALITH_STORAGE_MODE` decide qué hacen las subidas cuando hay varios backends:

- `mirror` (por defecto): cada canción se copia en todos. Es lo más seguro frente a una caída, pero gasta cuota en cada proveedor.
- `failover`: se queda en el primero que acepte la escritura; los demás solo sirven lecturas de respaldo. Es lo que hacía `AURALITH_STORAGE_MIRROR=false`, que se sigue leyendo como alias.
- `balance`: cada canción va **a uno solo**, el backend que menos canciones tiene. Así Neon y Supabase se reparten espacio y ancho de banda de reproducción en vez de duplicar todo. Si el elegido está lleno o caído, la subida pasa al siguiente.

El propietario puede cambiar entre **Copias** y **Repartido** desde la sección *Almacenamiento* del perfil, sin tocar Render: la elección se guarda en la base (`instance_settings`), se aplica al momento y sobrevive a reinicios. `AURALITH_STORAGE_MODE` solo marca el valor inicial cuando aún no hay nada guardado.

## Federación (V2, primera fase)

La federación permite que usuarios de instancias distintas interactúen sin un servidor central. Incluye identidad, descubrimiento, emparejamiento con aprobación, peticiones firmadas, amistades, playlists públicas y compartidas, bibliotecas e items remotos de solo lectura, streaming autorizado, moderación de instancias y búsqueda federada de pistas públicas. Está probada con dos servidores locales aislados; antes de considerarla lista para producción hay que validar la configuración y conectividad de las instancias reales. Por defecto la instancia es **privada** y no responde ni siquiera a `/.well-known/auralith`.

- **Privada o federada, desde el perfil**: el propietario elige en *Perfil → Federación* (o con `POST /api/federation/settings` y `{"mode": "private"|"federated"}`). La elección se guarda en `instance_settings`, se aplica al momento y sobrevive a reinicios; `AURALITH_FEDERATION_ENABLED` solo marca el valor inicial de una instalación nueva.
- **La tarjeta de Federación** muestra identidad, emparejamientos, solicitudes, entregas pendientes y controles para añadir, quitar, bloquear y desbloquear instancias. El secreto de emparejamiento se enseña una única vez, en el momento de crearlo.

- **Identidad**: un `instance_id` y un secreto de firma que se crean una vez y viven en `instance_settings`, así sobreviven a reinicios y despliegues. Se publica solo el id (y el nombre, `AURALITH_INSTANCE_NAME`) en `GET /.well-known/auralith`.
- **Descubrimiento**: `POST /api/federation/instances` con `{"url": "https://otra-instancia"}` lee el `/.well-known/auralith` remoto. Solo se acepta HTTPS, sin credenciales ni query, sin seguir redirecciones y rechazando hosts que resuelvan a loopback, rangos privados, link-local (metadatos de nube) o reservados.
- **Emparejamiento con aprobación**: añades la instancia por URL y la otra recibe una solicitud; su propietario la acepta o la rechaza desde *Perfil → Federación* (`GET /api/federation/requests`, `POST .../accept`, `DELETE ...`). La que inicia genera el secreto y lo envía con una prueba que lo liga a su id y a su URL pública; la receptora comprueba contra el `/.well-known/auralith` que el id no es de otra instancia y guarda la solicitud **sin crear un peer**. Hasta que el propietario acepta, la instancia ajena no puede firmar peticiones ni ocupar una plaza, así que una instancia falsa solo puede hacer churn en su propia cola y nunca desalojar ni bloquear un emparejamiento legítimo. Si el propietario ya había añadido a esa instancia por URL, se confirma al momento. `AURALITH_PUBLIC_URL` indica qué URL anuncia la instancia que inicia (detrás de un proxy conviene fijarla). Si la otra instancia es antigua o no responde, el emparejamiento cae al modo manual: `secret_created: true` y el secreto se enseña **una sola vez** para pegarlo allí, o se fuerza con `{"manual": true}`.
- **Desemparejar se propaga**: `DELETE /api/federation/instances/{id}` avisa por petición firmada a `POST /api/federation/unpair`, así que la otra instancia también olvida a esta; la respuesta trae `peer_notified`. Emparejarse sigue sin dar acceso a nada: solo intercambia identidad y una clave de firma.
- **Amigos remotos**: con `usuario@instancia` se busca la cuenta en la instancia emparejada (`POST /api/friends/remote`), se envía la solicitud firmada, y la otra persona la acepta o rechaza desde su perfil. Se puede quitar al amigo y bloquear o desbloquear en ambos sentidos: el bloqueo local manda aunque la otra instancia esté caída, y al desbloquear se avisa para limpiar su lado. Cada cuenta tiene una `federation_key` opaca y las peticiones solo llevan esa clave y el nombre visible, nunca un id numérico. Nada da acceso por sí solo: las playlists se comparten una a una y la biblioteca se concede aparte, amigo a amigo, y cada permiso se puede retirar cuando quieras.
- **Playlists remotas de solo lectura**: desde una playlist propia, *Compartir* envía la lista a un amigo de otra instancia (`POST /api/playlists/{id}/remote-shares`). La instancia receptora guarda una referencia con título, propietario, instancia y pistas ordenadas, sin audio ni rutas de almacenamiento, y la muestra en *Playlists → Compartidas contigo* (`GET /api/remote-playlists`). El origen empuja la lista otra vez al añadir o quitar pistas, y `POST /api/remote-playlists/{id}/refresh` la pide de nuevo. `DELETE /api/playlists/{id}/remote-shares/{share_id}` corta el acceso: la referencia desaparece en el otro lado, y un refresco que recibe 404 también la borra. Solo un amigo remoto aceptado puede recibirla; estar emparejado no basta. Quitar o bloquear al amigo retira las playlists remotas en ambos sentidos, y borrar la playlist o desemparejar la instancia también elimina las referencias.
- **Playlists públicas y búsqueda federada**: el propietario puede marcar playlists como públicas y añadir referencias de otras instancias emparejadas. La búsqueda federada solo consulta pistas presentes en playlists públicas de pares compatibles; agrupa duplicados por ISRC o, si falta, por título y artista normalizados. Muestra las instancias que ofrecen cada resultado y la latencia de respuesta de búsqueda (no el ancho de banda del audio). Se puede reproducir desde el origen sin suscribirse a la playlist; las playlists privadas y las bibliotecas no participan en esta búsqueda.
- **Bibliotecas remotas de solo lectura**: desde *Perfil → Amigos*, junto a un amigo de otra instancia, *Compartir biblioteca* crea una concesión explícita (`POST /api/remote-library/shares`) y avisa al otro lado por petición firmada. La instancia del amigo solo guarda a quién pertenece y cuánto hay; al abrirla (`GET /api/remote-library/{id}`) pide los metadatos al origen, que responde únicamente mientras existan la concesión y la amistad. No se copia ni se cachea el catálogo, no viaja audio, ruta de archivo ni nombre de fichero, y las pistas ocultas del propietario quedan fuera. Un cambio en el origen aparece en la siguiente apertura sin reenviar nada. `DELETE /api/remote-library/shares/{share_id}` revoca el acceso; quitar o bloquear al amigo, o desemparejar la instancia, lo retira también.
- **Perfil remoto y privacidad**: cada cuenta elige en *Perfil → Perfil remoto* si sus amigos de otras instancias ven su perfil (`POST /api/profile/remote` con `visibility`: `friends` o `private`) y si incluye estadísticas (`show_stats`). El perfil se pide por un endpoint firmado (`POST /api/federation/profiles`), exige una amistad remota aceptada y solo devuelve nombre, usuario y, cuando el dueño lo activa, recuentos de pistas visibles, playlists y lo compartido con ese amigo; nunca títulos, playlists, rutas ni audio. La instancia receptora no guarda nada: `GET /api/friends/remote/{id}/profile` pregunta al origen cada vez, así que pasar a privado surte efecto de inmediato. En *Amigos* cada amigo remoto tiene **Ver perfil**.
- **Canciones y álbumes sueltos**: desde una pista (biblioteca, artista o álbum) o una tarjeta de álbum, *Compartir* la envía a un amigo de otra instancia (`POST /api/remote-item-shares` con `kind`, `track_id` o `album`/`artist` y `handle`). La instancia receptora guarda solo una referencia con sus metadatos y la muestra en *Playlists → Canciones y álbumes de amigos* (`GET /api/remote-items`); al abrirla (`GET /api/remote-items/{id}`) pide la instantánea actual al origen, así que una pista oculta o borrada desaparece sin reenviar nada. La reproducción usa el mismo permiso efímero por pista (`POST /api/remote-items/{id}/tracks/{track_id}/stream-url`) y el navegador tira del audio **directo al origen**. `DELETE /api/remote-item-shares/{share_id}` retira el acceso al momento; quitar o bloquear al amigo, desemparejar la instancia, borrar una pista compartida suelta o la pista de un álbum compartido también corta lo que corresponda. Un álbum se identifica por nombre y artista, igual que lo agrupa la biblioteca.
- **Audio desde una biblioteca concedida**: escuchar es un permiso aparte de navegar (`allow_audio`, apagado por defecto), así que compartir el catálogo no expone el audio de golpe. El propietario lo activa o lo apaga con `PATCH /api/remote-library/shares/{share_id}` y `{"allow_audio": true|false}`. Con el audio activo, el detalle de la biblioteca tiene play por pista: la instancia receptora pide al origen un permiso efímero (`POST /api/remote-library/{id}/tracks/{track_id}/stream-url`) y el navegador reproduce **directo desde el origen** con `Range`, igual que en una playlist compartida. Cada petición de stream vuelve a comprobar la concesión, el interruptor, la amistad y que la pista siga visible; apagar el audio, revocar el share, ocultar o borrar la pista, bloquear al amigo o desemparejar corta al momento un token ya emitido. No se copia ni se cachea nada en la instancia receptora.
- **Audio remoto autorizado**: el detalle de una playlist compartida tiene play por pista. La instancia receptora pide al origen, con una petición firmada, un permiso efímero para esa pista (`POST /api/federation/audio/grant`); el origen comprueba el share, el interruptor de audio del share, la amistad aceptada y que la pista siga en la playlist, y devuelve una URL con un token de un solo recurso que caduca a los 120 s (`AURALITH_FEDERATION_AUDIO_GRANT_TTL_SECONDS`). El navegador pide el audio **directo al origen** (`GET /api/federation/audio/{token}`) con `Range`, así que la instancia receptora nunca transporta ni guarda bytes. Solo se guarda el SHA-256 del token, con tope de usos y de filas, y el token se redacta del log de accesos. El propietario puede apagar el audio de un share concreto (`PATCH /api/playlists/{id}/remote-shares/{share_id}` con `{"allow_audio": false}`), y bloquear o quitar al amigo, revocar el share, borrar la playlist o la pista, o desemparejar invalida al momento cualquier permiso ya emitido. El reproductor pide un permiso nuevo una sola vez si el token caduca en pausa o al buscar, y las pistas remotas no entran en favoritos, historial ni en el traspaso entre dispositivos.
- **Jams federados**: el anfitrión invita a un amigo remoto aceptado a su jam (`POST /api/jams/{code}/federate`) eligiendo una playlist ya compartida con `allow_audio`. La cuenta invitada ve el jam en *Jam*, se une y puede controlar reproducción, buscar y editar la cola. Las operaciones de estado y control son peticiones HMAC firmadas entre las instancias; el navegador no recibe el secreto de emparejamiento. Los tracks, la cola y la reproducción quedan limitados a la playlist compartida, y el audio se sirve con los grants temporales existentes. Los clientes remotos sincronizan el estado por polling firmado cada ~1,8 s; los jams locales siguen usando WebSocket. La amistad aceptada, el emparejamiento y el permiso de audio se vuelven a comprobar, y al revocar cualquiera el acceso remoto termina.
- **Peticiones firmadas**: HMAC-SHA256 sobre `MÉTODO\nRUTA\nTIMESTAMP\nNONCE\nSHA256(cuerpo)`, con las cabeceras `X-Auralith-Instance`, `X-Auralith-Timestamp`, `X-Auralith-Nonce` y `X-Auralith-Signature`.
- **Anti-replay**: el receptor guarda cada nonce aceptado durante el doble de la ventana de reloj (±300 s) y rechaza repetirlo; las marcas de tiempo fuera de esa ventana también se rechazan. La tabla se poda sola.
- **Límites**: 60 peticiones firmadas por minuto y por instancia (`AURALITH_FEDERATION_REQUEST_LIMIT_PER_MINUTE`); el resto responde 429. Los permisos de audio se emiten como máximo 30 veces por minuto y oyente (`AURALITH_FEDERATION_AUDIO_GRANT_LIMIT_PER_MINUTE`), con 600 peticiones por permiso y 3 permisos vivos por pista y oyente. Las solicitudes esperando aprobación tienen su propia cola (`AURALITH_FEDERATION_MAX_PENDING`, 100, y `AURALITH_FEDERATION_MAX_PENDING_PER_ADDRESS`, 10): cada origen solo reemplaza sus propias solicitudes más antiguas, y ninguna toca a los peers ya aceptados. El tope de peers (`AURALITH_FEDERATION_MAX_INSTANCES`, 100) solo lo llena el propietario al aceptar; si está lleno, hay que quitar uno antes.
- **Gestión solo para el propietario**: `GET /api/federation` (estado e instancias emparejadas), `POST /api/federation/instances` y `DELETE /api/federation/instances/{instance_id}`. El secreto nunca se devuelve después de crearse.

Firmar una petición desde otra instancia:

```python
from apps.api.infrastructure.federation import signing

headers = signing.signature_headers(secret, mi_instance_id, "POST", "/api/federation/verify")
requests.post("https://otra-instancia/api/federation/verify", headers=headers)
```

**Pruebas de dos instancias**: `tests/test_federation_live.py` levanta dos servidores uvicorn reales en loopback, con bases de datos, almacenamiento e identidades separadas, y prueba emparejamiento simétrico, firmas en ambos sentidos, replay, instancias privadas, desemparejamiento, amigos remotos, playlists remotas de solo lectura (compartir, refrescar, propagar cambios y revocar), bibliotecas remotas (invisibles por defecto, concesión por amigo, metadatos sin copia, pistas ocultas excluidas y revocación por share, bloqueo, eliminación del amigo o desemparejamiento), jams federados (invitación solo a amigos, sincronización firmada, pistas limitadas a la playlist, cola, streaming por grant y revocación) y audio remoto (reproducción con 200/206 sin copia, permisos por pista, caducidad y revocación inmediata por bloqueo, share, `allow_audio` y desemparejado), incluido el audio de una biblioteca concedida (apagado por defecto, activación por el dueño, pistas ocultas fuera y revocación inmediata), canciones o álbumes sueltos (referencia sin copia, reproducción directa desde el origen, pistas ocultas fuera y revocación por share, eliminación del amigo o borrado de la pista: el share suelto se revoca y el álbum compartido sigue sin esa pista) y perfil remoto (visible por defecto sin estadísticas, recuentos con pistas ocultas fuera, privacidad inmediata y acceso denegado sin amistad aceptada, con bloqueo, con una relación desincronizada o desde otra cuenta local). No usa Render ni gasta ancho de banda; `AURALITH_FEDERATION_LIVE=0` lo salta. El permiso para hablar por HTTP con `127.0.0.1` existe solo con `AURALITH_ENV=development`, `AURALITH_FEDERATION_TEST_LOOPBACK=true` y los orígenes exactos en `AURALITH_FEDERATION_TEST_HOSTS`; en producción se sigue exigiendo HTTPS a direcciones públicas.

Ya hay **amigos remotos**, **playlists remotas de solo lectura**, **bibliotecas remotas de solo lectura** y **audio remoto autorizado** entre instancias emparejadas: una playlist se comparte con un amigo, la otra instancia guarda metadatos y sus pistas, el origen manda cambios o revoca el acceso, y el amigo puede reproducir cada pista desde el origen con un permiso efímero. Una biblioteca se concede amigo a amigo y se abre contra el origen; su dueño puede permitir además el audio pista a pista. Una canción o un álbum concreto se puede enviar suelto, con metadatos aquí, audio en el origen y permiso revocable. El perfil remoto es otra decisión del dueño: puede ocultarlo o mostrar solo recuentos, y se consulta al origen en cada apertura.

Las pistas de una **playlist remota** pueden copiarse a las descargas de la instancia receptora cuando el dueño habilita la descarga para esa playlist pública o para un amigo concreto. Se validan como MP3/FLAC y se guardan en el almacenamiento configurado en la instancia receptora; la cuota predeterminada es 1 GiB por cuenta y el límite por archivo es 100 MiB. Se pueden ajustar con `AURALITH_OFFLINE_QUOTA_BYTES` y `AURALITH_OFFLINE_MAX_FILE_BYTES` (este último no puede superar 100 MiB). La copia deja de depender del origen para reproducirse. En la PWA, el navegador guarda además una copia local en IndexedDB (hasta 512 MiB por navegador) para reproducirla sin conexión desde *Descargas*; el botón *Liberar espacio* borra esas copias locales sin tocar las del servidor. Las revocaciones y la retirada del permiso borran copias al recibirse; en una playlist pública, que no mantiene una lista de suscriptores, la limpieza ocurre al actualizar la referencia. Si la instancia receptora está desconectada, la limpieza queda pendiente hasta que pueda recibir la revocación o actualizar la playlist.

Los **jams federados** invitan a un amigo remoto aceptado a una sala local usando una playlist ya compartida con audio permitido. El receptor muestra la invitación en *Jam*; el participante remoto puede controlar reproducción, buscar dentro de esa playlist y editar la cola. Las peticiones firmadas entre instancias validan amistad, invitación y permiso del audio en cada operación; la instancia receptora obtiene el audio con los grants temporales existentes, sin copiarlo. El estado se sincroniza mediante consultas firmadas periódicas (aprox. cada 1,8 s), por lo que puede haber algo más de latencia que en un jam local, que usa WebSocket. Revocar la amistad, el permiso de audio o el emparejamiento corta el acceso al estado y al audio. Estar emparejado nunca da acceso automático a un recurso.

## Subidas: cero confianza

El nombre del archivo y el `Content-Type` que manda el navegador los elige quien sube, así que no deciden nada: solo indican qué estructura tiene que haber dentro. Antes de guardar una canción se comprueba el contenido real (cabecera FLAC, o una cabecera de trama MPEG con bitrate, frecuencia y capa existentes), después Mutagen tiene que reconocer el mismo formato que dice la extensión y con duración mayor que cero, y la portada incrustada pasa por el mismo límite de tamaño que las subidas normales. Un MP3 que solo tiene una etiqueta ID3 y bytes cualesquiera, o un FLAC que en realidad es otra cosa, se rechazan con 400 y no llegan al almacenamiento.

Nada que venga de otra instancia se ejecuta ni se sirve sin comprobarlo: los grants de descarga están ligados a un recurso con permiso explícito, el cliente federado limita el tamaño y no sigue redirecciones, y el audio recibido vuelve a pasar la validación MP3/FLAC antes de guardarse. La recepción y el streaming usan el almacenamiento configurado en la instancia receptora.

Las lecturas siempre prueban el backend que sirvió el archivo la última vez y después los demás, así que da igual dónde esté cada canción: se reproduce igual y un proveedor con la cuota agotada se salta solo.

Cuando el backend sabe firmar URLs (el endpoint S3 de Neon y Supabase Storage saben), `GET /api/tracks/{id}/stream` responde un `302` a una URL temporal del almacén y el navegador descarga el audio directo de Neon o Supabase: este servidor solo devuelve la redirección y no gasta ancho de banda en la reproducción. La firma HMAC del enlace de stream se sigue exigiendo. Si ningún backend puede firmar el archivo (disco local, Google Drive o una cuota agotada), la API lo sirve como antes; `AURALITH_STORAGE_REDIRECTS=false` fuerza siempre ese camino.

Con `balance`, el propietario puede repartir la biblioteca existente:

- `GET /api/maintenance/storage/usage` dice cuántas canciones y en qué backend están.
- `POST /api/maintenance/storage/move?count=20` mueve canciones del backend más cargado al más vacío: copia, comprueba el tamaño y borra la copia anterior. Las canciones subidas antes del reparto también se pueden mover.

### Base de datos de respaldo

`AURALITH_DB_STANDBY_URL` apunta a un segundo PostgreSQL que recibe **todo** el contenido de la base principal (usuarios, sesiones, invitaciones, catálogo, playlists, favoritos, estadísticas). El mirror inserta, actualiza y borra filas para que coincida, cada `AURALITH_DB_MIRROR_INTERVAL_SECONDS` (900 por defecto, 0 para sincronizar solo a mano) y cuando el propietario llama a `POST /api/maintenance/db/sync`.

1. Define `AURALITH_DB_STANDBY_URL` en Render con el PostgreSQL de respaldo. Al arrancar, el contenedor aplica las migraciones en la base principal y también en el respaldo; si el respaldo no está accesible, avisa en el log y la API arranca igual.
2. **La conmutación es automática**: si la base principal no responde al arrancar (una cuota agotada rechaza todas las conexiones), se migra el respaldo y la API arranca en él en lugar de tumbar el deploy. Se sondean las dos antes de elegir; `AURALITH_DB_PROBE_TIMEOUT_SECONDS` (10 por defecto) limita la espera. Si tampoco responde el respaldo, el arranque falla con el error de las dos.
3. La elección **se recuerda** en el propio respaldo (`instance_settings.database_failover`): los reinicios posteriores siguen en él aunque la principal ya haya vuelto, para no volver a una base a la que le faltan las filas escritas durante la caída (el mirror las borraría). `GET /api/maintenance/db/failover` dice en cuál estáis; `DELETE /api/maintenance/db/failover` borra el registro y el siguiente reinicio vuelve a sondear `AURALITH_DB_URL`.
4. Antes de borrarlo, copia a la antigua principal lo escrito durante la caída: pon las dos URLs al revés (`AURALITH_DB_URL` = respaldo, `AURALITH_DB_STANDBY_URL` = la antigua principal), llama a `POST /api/maintenance/db/sync` y después vuelve a dejarlas como estaban. El audio no se copia aquí: vive en el almacenamiento, que ya cae al otro backend.

Fuera de Docker, crea el esquema una vez con `AURALITH_DB_URL="<url del respaldo>" alembic upgrade head`.

Supabase no acepta `db.<ref>.supabase.co` desde Render (es solo IPv6 y el backend lo rechaza): usa el pooler compartido, `postgresql://postgres.<ref>:<contraseña>@aws-<n>-<región>.pooler.supabase.com:5432/postgres`. Copia el host tal cual del diálogo **Connect** del panel: el número de `aws-<n>` es un índice de clúster, no parte de la región, y `aws-0` no sirve por defecto (responde `FATAL: (ENOTFOUND) tenant/user ... not found`). Si el proyecto no está en el índice configurado, el backend prueba los demás índices al arrancar, así que un `aws-0` equivocado ya no tumba el deploy.

Entre dos sincronizaciones se pueden perder los cambios más recientes (por ejemplo, un inicio de sesión de los últimos minutos); llama a la sincronización manual justo antes de cambiar de base si quieres ajustarlo al segundo.

La aplicación deberá poder cambiar de proveedor sin modificar los módulos de biblioteca o reproducción.

Los archivos estarán almacenados en buckets privados.

El backend validará los permisos antes de generar URLs firmadas de duración limitada.

---

# 11. Reproductor

El reproductor será global y persistente.

No se reiniciará al cambiar de página.

## Funcionalidades

- Play.
- Pause.
- Previous.
- Next.
- Seek.
- Volume.
- Shuffle.
- Repeat.
- Queue.
- Add to queue.
- Play next.
- Remove from queue.
- Clear queue.
- Persistencia del estado.
- Reproducción en segundo plano cuando el navegador lo permita.
- Media Session API.
- Controles en pantalla de bloqueo compatibles.
- Controles Bluetooth compatibles.

## Arquitectura

El backend autoriza la reproducción y genera URLs temporales.

La reproducción normal no pasará por el backend de Render.

```text
Frontend Player
      │
      ▼
Backend Authorization
      │
      ▼
Signed URL
      │
      ▼
Private Storage
      │
      ▼
Audio Streaming
```

El reproductor deberá soportar:

- HTTP Range.
- Seek.
- Progressive playback.
- Buffering.
- Refresh de URLs expiradas.

---

# 12. Playlists

Los usuarios podrán crear playlists privadas.

## Funcionalidades

- Crear playlist.
- Eliminar playlist.
- Renombrar.
- Descripción.
- Añadir canciones.
- Eliminar canciones.
- Reordenar.
- Play.
- Shuffle.
- Añadir playlist a la cola.
- Portada personalizada.
- Importación de playlists.

## Visibilidad

```text
PRIVATE
SHARED
```

La visibilidad pública se podrá añadir en el futuro cuando tenga sentido.

---

# 13. Favoritos

Cada usuario tendrá sus propios favoritos.

Los favoritos serán independientes de las playlists.

Se podrán:

- Marcar canciones.
- Desmarcar canciones.
- Consultar favoritos.
- Reproducir favoritos.
- Añadir favoritos a playlists.

---

# 14. Búsqueda

La búsqueda será global dentro de la biblioteca del usuario.

Se podrá buscar por:

- Título.
- Artista.
- Album.
- Género.
- Metadata.

La búsqueda utilizará PostgreSQL Full Text Search y `pg_trgm` cuando resulte útil.

Se incluirá:

- Búsqueda fuzzy.
- Normalización.
- Resultados paginados.
- Filtros.
- Ordenación.

La búsqueda respeta las canciones ocultas por la cuenta autenticada.

---

# 15. Importación de playlists

La importación CSV está disponible en V1; las integraciones con servicios externos se mantienen como evolución sujeta a sus APIs y condiciones de uso.

## V1

### CSV
La importación CSV ya está disponible. Admite UTF-8 (con o sin BOM), separadores comunes y hasta 500 canciones/2 MB. Reconoce campos como:

- Title.
- Artist.
- Album.
- Duration.
- ISRC.
- Position.

Las coincidencias exactas se añaden a una playlist nueva; las aproximadas se presentan como sugerencias para confirmar manualmente. El informe conserva las canciones no encontradas, ambiguas, duplicadas o inválidas. No se importa audio desde el CSV.

### Spotify

Integración mediante OAuth y credenciales propias de la instancia o aplicación, dependiendo de las restricciones actuales del proveedor.

Se utilizará únicamente para obtener metadata y referencias de canciones.

### YouTube / YouTube Music

Integración mediante métodos autorizados y compatibles con las condiciones de uso de los proveedores.

No se descargará ni extraerá audio de Spotify, YouTube ni otros servicios.

---

# 16. Matching de canciones

Al importar un CSV, las canciones se buscan en el catálogo visible para esa cuenta. ISRC y artista+título normalizados se usan para coincidencias exactas; duración y álbum ayudan a detectar ambigüedades, y las sugerencias aproximadas requieren confirmación.

## Matching cascade

```text
ISRC Exact Match
       │
       ▼
Normalized Artist + Title
       │
       ▼
Artist + Title + Duration
       │
       ▼
Album Matching
       │
       ▼
Fuzzy Matching
       │
       ▼
Manual Review
```

## Resultados

```text
EXACT
HIGH_CONFIDENCE
REVIEW_REQUIRED
UNMATCHED
DUPLICATE
INVALID
```

El sistema deberá detectar diferentes versiones:

- Live.
- Acoustic.
- Remastered.
- Remix.
- Radio Edit.
- Instrumental.
- Extended.
- Demo.

No se deberán eliminar automáticamente las diferencias entre versiones.

## Informe de importación

Después de importar una playlist, se mostrará:

- Canciones encontradas.
- Canciones no encontradas.
- Matches exactos.
- Matches aproximados.
- Canciones que necesitan revisión.
- Duplicados.
- Errores.

---

# 17. Compartición

En V1 la compartición es explícita y revocable dentro de la instancia, y no depende de la amistad: el propietario concede acceso por nombre de usuario, elige si es «solo lectura» o «puede editar» y puede quitarlo en cualquier momento. Quien la recibe la guarda en su biblioteca con un clic y la ve en sus listas marcada con el autor, aunque no sea suya; los colaboradores añaden y quitan canciones, mientras que el título, la portada, el borrado y la gestión de accesos siguen siendo del propietario.

El catálogo de audio ya es común a toda la instancia, así que la compartición controla la visibilidad de la playlist y quién puede modificarla, no el acceso a las canciones. Los niveles separados `VIEW` / `PLAY` solo tendrían sentido con bibliotecas privadas por usuario, que pertenecen a V1.5.

La amistad no será necesaria para compartir recursos.

## Recursos compartibles

- Playlists.
- Canciones.
- Álbumes.

## Permisos

```text
VIEW
PLAY
```

La compartición deberá ser explícita, revocable y independiente de la relación entre usuarios.

Ser amigo de alguien no dará acceso automático a su biblioteca.

## Jams: escuchar juntos

Un jam es una sala temporal dentro de la instancia. Cualquier cuenta crea uno, recibe un código de seis caracteres y lo comparte; quien lo introduce entra en la misma sala y escucha lo mismo que el resto.

- El estado vive en la base de datos, no en memoria: el track actual, la posición, si está en pausa, la cola y los participantes.
- La sincronización viaja por WebSocket (`/ws/jam/{code}`) y el primer mensaje del socket autentica con el token de sesión. Al conectar se recibe un snapshot completo, así que quien entra tarde o recarga la página cae en el segundo correcto y recupera la cola.
- Cualquier participante controla la reproducción: play, pausa, salto, seek y añadir a la cola. Solo el anfitrión termina el jam.
- El reproductor global obedece al jam mientras estás dentro: sus botones de play y siguiente envían la orden a la sala en lugar de reproducir en local.
- Un jam es invisible hasta unirse: consultar, controlar o encolar sin ser participante devuelve 403.

En un jam local, quien tiene el código puede entrar. Para invitar a otra instancia, el anfitrión elige un amigo remoto aceptado y una playlist que ya tenga compartida con audio permitido; la otra cuenta recibe una invitación en *Jam*. Los mensajes de estado y control viajan firmados entre los servidores y solo contienen metadatos de esa playlist. El audio usa los grants remotos revocables; la instancia receptora nunca recibe rutas de almacenamiento ni claves de emparejamiento.

---

# 18. Sistema de amigos — V1.5

El sistema de amigos local está implementado: todos los usuarios pertenecen a la misma instancia y la amistad es opt-in en ambos sentidos.

## Funcionalidades

- Enviar solicitud de amistad por nombre de usuario exacto.
- Aceptar o rechazar una solicitud recibida.
- Cancelar una solicitud enviada.
- Eliminar un amigo.
- Bloquear y desbloquear a otro usuario; mientras está bloqueado no puede enviar solicitudes, y el bloqueo revoca los shares de playlist entre ambos en los dos sentidos e impide que cualquiera de los dos vuelva a compartir playlists con el otro mientras dure.
- Compartir playlists con amigos, reutilizando los shares con rol de solo lectura o editor que ya existían.

Ser amigo no da acceso automático a la biblioteca, a las canciones ni a las playlists de nadie: la biblioteca se concede aparte, amigo a amigo, cada playlist se comparte una a una, y todo se puede revocar. La búsqueda de usuarios y los perfiles públicos no están implementados.

---

# 19. Sistema de amigos descentralizado — V2

La federación permitirá que usuarios pertenecientes a diferentes instancias puedan interactuar.

## Arquitectura

Cada instancia será independiente.

No existirá un servidor central obligatorio.

```text
┌─────────────────────┐
│ Instance A          │
│                    │
│ User: Andrés       │
│                    │
│ Database A         │
└─────────┬──────────┘
          │
          │ Secure Federation API
          │
          ▼
┌─────────────────────┐
│ Instance B          │
│                    │
│ User: Juan         │
│                    │
│ Database B         │
└─────────────────────┘
```

## Requisitos

- Remote identity.
- Instance discovery.
- Remote friend requests.
- Request acceptance.
- Friend removal.
- Blocking.
- Remote profile visibility.
- Remote playlist sharing.
- Authentication between instances.
- Signed requests.
- Replay protection.
- Rate limiting.
- Abuse protection.
- SSRF protection.
- Permission validation.
- Federation API.

## Principio de privacidad

La federación nunca dará acceso automáticamente a una biblioteca.

Cada recurso deberá comprobar sus permisos independientemente de la amistad.

---

# 20. Seguridad

La seguridad debe proteger la biblioteca sin convertir una instancia pequeña en una plataforma que necesite infraestructura pesada para funcionar. **Render Free es una referencia de eficiencia para las funciones básicas, no un límite al que deban quedar atadas las instalaciones con más recursos.**

## Seguridad ligera por diseño

> **Política de arquitectura:** Auralith prioriza controles de coste acotado, el intercambio de metadatos y el streaming autorizado frente a replicar medios. No hay replicación automática: las copias offline son una acción explícita limitada a playlists cuyo dueño permite la descarga y sujetas a cuotas. El antivirus, el sandboxing y el análisis avanzado podrán ser capacidades opcionales para despliegues con recursos adicionales.

Esta política describe el objetivo arquitectónico; **no afirma que la federación o todas las protecciones propuestas ya estén implementadas**. Los controles del MVP se resumen en [SECURITY.md](SECURITY.md).

### Compartir referencias, no copias

En una futura federación, la instancia receptora guardará una referencia remota —por ejemplo, identificador, título, artista, duración, origen y permiso—, no una copia del archivo.

```mermaid
sequenceDiagram
    participant B as Instancia B
    participant A as Instancia A · origen
    participant P as Reproductor
    B->>A: Solicitar reproducción de una referencia remota
    A->>A: Verificar identidad, permiso y disponibilidad
    A-->>B: Conceder autorización temporal
    B->>P: Entregar acceso al stream autorizado
    A-->>P: Audio en streaming, sin réplica permanente en B
```

La autorización temporal y el protocolo federado ya funcionan en esta primera fase: permisos efímeros por pista y streaming directo desde la instancia que tiene el archivo. Las bibliotecas remotas permiten navegar metadatos sin copiarlos. Las descargas de playlists remotas son opt-in, limitadas y revocables cuando la instancia receptora recibe el cambio. Este enfoque evita la replicación automática, aunque una copia autorizada ocupa almacenamiento y añade tráfico de descarga. **No elimina el riesgo del audio remoto:** el reproductor y sus decodificadores siguen procesando contenido externo. Se necesitarán formatos permitidos, software actualizado, límites y controles de confianza; el streaming no es una garantía de que el contenido sea seguro.

### Ingestión asíncrona y acotada

El procesamiento intensivo no debe bloquear el reproductor ni las peticiones normales. Como objetivo de arquitectura, las tareas de importación se encolarán y procesarán con concurrencia baja y límites explícitos; el MVP no requiere antivirus, transcodificación ni una flota de workers.

```mermaid
flowchart LR
    I[Subida o importación] --> Q[Cola limitada]
    Q --> W[Worker único o<br/>concurrencia reducida]
    W --> V[Validar formato y tamaño]
    W --> H[Calcular hash]
    W --> M[Extraer metadata limitada]
    W --> C[Validar artwork]
    V --> R[Guardar resultado]
    H --> R
    M --> R
    C --> R
    R --> D[(Almacenamiento)]
```

Límites deseables: concurrencia, duración, memoria y tamaño máximos; reintentos controlados; y cola de espera cuando el servidor esté ocupado. La reproducción y el uso normal de la API deben tener prioridad. Estos límites forman parte del diseño objetivo y deben implementarse y probarse en el flujo de jobs antes de depender de ellos.

### Controles según recursos

| Nivel | Entorno orientativo | Enfoque |
|---|---|---|
| **1 · Lightweight** | Render Free / instancia pequeña | Límites y validaciones básicas, hashes, metadata acotada, rate limiting; sin antivirus pesado, transcodificación o replicación por defecto. |
| **2 · Hardened** | VPS o NAS con recursos adicionales | Análisis antivirus opcional, sandbox de procesamiento, caché controlada y más workers. |
| **3 · High Security** | Despliegue que prioriza aislamiento | Procesamiento aislado, reglas de federación restrictivas, auditoría, allowlist de instancias y revisión manual del contenido compartido. |

| Control | Coste relativo | Política |
|---|---:|---|
| HTTPS y autenticación entre instancias | Bajo | Obligatorio antes de federar |
| Rate limiting y límites de tamaño | Bajo | Básico |
| Validación de MIME y firma del formato | Bajo | Básico; no confiar solo en la extensión |
| Hash SHA-256 y límites de metadata/artwork | Bajo | Básico |
| Autorizaciones firmadas y de corta duración | Bajo | Para acceso remoto, cuando se implemente |
| Antivirus completo y sandbox por archivo | Medio/alto | Opcional según despliegue |
| Re-encode y réplica automática de audio | Alto | No por defecto |
| Caché federada de audio | Variable | Opcional y futura |

### Identidad, autenticación y permisos

- **MVP actual:** contraseñas con Argon2id, cookies de sesión HTTP-only, caducidad de sesión, rate limiting acotado, comprobaciones de origen y permisos de cuenta, según los controles descritos en [SECURITY.md](SECURITY.md).
- **Federación:** autenticación mutua entre instancias, solicitudes firmadas, protección contra repetición, límites de tasa y validación de permisos en cada recurso.
- La amistad o la existencia de una identidad remota nunca concede por sí sola acceso a una biblioteca.
- Aplicar mínimo privilegio y denegar por defecto. Verificar los permisos en el servidor, no confiar en IDs ni autorizaciones declaradas por el cliente.
- No exponer claves de servicio, secretos OAuth ni claves internas al frontend.

### Archivos, almacenamiento e integraciones

- Limitar tamaño, formatos, metadata y artwork; validar el contenido real además de la extensión.
- Sanitizar metadata y nombres. No ejecutar archivos subidos.
- Mantener almacenamiento privado y validar autorización antes de servir archivos.
- Usar hashes para identificar contenido; no confundir un hash con un análisis antivirus.
- Las integraciones que acepten URLs deben bloquear localhost, redes privadas, link-local, servicios internos y redirecciones peligrosas para reducir SSRF.
- No registrar contraseñas, tokens, credenciales, URLs firmadas ni metadata personal innecesaria.

### Controles existentes en el MVP

El MVP ya incluye los controles descritos en [SECURITY.md](SECURITY.md), entre ellos hashing Argon2id, sesiones HTTP-only, límites de subida, validación de MP3/FLAC, rate limiting de login y peticiones, y límites de restauración ZIP. El rate limiter de la API es local al proceso: no sustituye la protección perimetral contra DDoS. La federación, la cola de workers, el antivirus y el sandbox siguen siendo capacidades futuras.

---

# 21. Arquitectura técnica

## Stack actual del MVP

El MVP está implementado como un **monolito modular**. No requiere microservicios ni una cola de workers dedicada para el uso básico; los proveedores de datos y almacenamiento se configuran sin acoplar la API a un único servicio.

| Componente | Implementación actual |
|---|---|
| Frontend | Svelte 5 + Vite |
| API | Python + FastAPI |
| Acceso a datos | SQLAlchemy |
| Base de datos | SQLite por defecto; PostgreSQL configurable |
| Almacenamiento | Local, Supabase Storage o backend S3-compatible |
| Contraseñas y sesiones | Argon2id y sesiones HTTP-only |
| Metadata de audio | Mutagen |
| Desarrollo local | Docker Compose |

El despliegue puede usar SQLite y almacenamiento local en Docker, o separar frontend, API, base de datos y almacenamiento usando los proveedores configurados. Consulta la guía de despliegue en inglés al principio de este documento.

## Evolución prevista

- Mantener los límites modulares y extraer servicios solo si hay una necesidad operativa demostrable.
- Ejecutar importación y análisis en jobs con límites de concurrencia, memoria, tamaño y tiempo; no convertir workers adicionales en requisito de una instancia pequeña.
- Mantener FFmpeg, antivirus, sandboxing y caché como capacidades opcionales cuando el caso de uso y los recursos lo justifiquen.
- Explorar Drive/Dropbox como tier secundario frío con recuperación bajo demanda y caché acotada; no como almacenamiento de streaming principal del MVP.
- Añadir protocolos de identidad y compartición federada solo después de definir autenticación entre instancias, autorización, límites y protección contra abuso.
- Permitir que cada instancia opere de forma independiente, sin dependencia obligatoria de infraestructura central.

---

# 22. Arquitectura modular

```text
Personal Music Cloud
│
├── Identity
├── Instance Management
├── User Management
├── Authentication
├── Sessions
├── Library
├── Metadata
├── Storage
├── Playback
├── Playlists
├── Favorites
├── Search
├── Importers
├── Matching
├── Jobs
├── Sharing
├── Quota Management
├── Settings
├── Dashboard
├── Observability
│
├── Social [Future]
│   ├── Friends
│   ├── Profiles
│   └── Blocking
│
└── Federation [V2]
    ├── Remote Identity
    ├── Instance Discovery
    ├── Federation API
    ├── Remote Friends
    └── Remote Sharing
```

---

# 23. Jobs

El procesamiento asíncrono es una capacidad prevista para importaciones y operaciones costosas; no es una dependencia del MVP ligero. Cuando se implemente, los procesos pesados no se ejecutarán directamente en peticiones HTTP.

Se buscará utilizar un sistema persistente de jobs con reintentos, cancelación, progreso y ejecución idempotente.

## Jobs

- Upload processing.
- Metadata extraction.
- Cover extraction.
- Duplicate detection.
- Playlist import.
- Matching.
- Storage operations.

## Estados

```text
PENDING
CLAIMED
RUNNING
COMPLETE
RETRY_WAIT
FAILED
CANCELLED
```

El sistema deberá soportar:

- Persistencia.
- Retry.
- Timeout.
- Cancelación.
- Progress.
- Recovery.
- Idempotency.
- Concurrency limits.

La cola podrá apoyarse inicialmente en la base de datos configurada, evitando incorporar un servicio dedicado mientras no sea necesario.

---

# 24. Base de datos

## Core

```text
instances
instance_members
invitations
profiles
user_settings
user_sessions
```

## Library

```text
artists
albums
tracks
track_files
genres
track_genres
```

## User data

```text
playlists
playlist_tracks
favorites
listening_history
```

## Importers

```text
provider_connections
import_jobs
import_items
```

## Sharing

```text
sharing_permissions
```

## Future social

```text
friendships
user_blocks
```

## Future federation

```text
remote_users
remote_instances
federation_requests
```

---

# 25. Repository structure

```text
personal-music-cloud/
│
├── apps/
│   ├── web/
│   │   ├── routes/
│   │   ├── components/
│   │   ├── player/
│   │   ├── library/
│   │   ├── playlists/
│   │   ├── dashboard/
│   │   ├── admin/
│   │   └── social/
│   │
│   └── api/
│       ├── core/
│       ├── application/
│       ├── modules/
│       │   ├── identity/
│       │   ├── instances/
│       │   ├── users/
│       │   ├── authentication/
│       │   ├── sessions/
│       │   ├── library/
│       │   ├── metadata/
│       │   ├── storage/
│       │   ├── playback/
│       │   ├── playlists/
│       │   ├── favorites/
│       │   ├── search/
│       │   ├── importers/
│       │   ├── matching/
│       │   ├── jobs/
│       │   ├── sharing/
│       │   └── settings/
│       ├── infrastructure/
│       └── tests/
│
├── packages/
│   ├── shared-types/
│   ├── metadata/
│   ├── matching/
│   ├── importer-contracts/
│   └── storage-contracts/
│
├── supabase/
│   ├── migrations/
│   ├── seed.sql
│   └── config.toml
│
├── deployment/
│   ├── vercel/
│   ├── render/
│   └── docker/
│
├── docs/
│   ├── master-design.md
│   ├── architecture.md
│   ├── security.md
│   ├── multi-user.md
│   ├── sharing.md
│   ├── self-hosting.md
│   ├── storage.md
│   ├── spotify.md
│   ├── youtube.md
│   ├── backup-restore.md
│   ├── contributing.md
│   └── agent-guidelines.md
│
├── .github/
│   └── workflows/
│
├── AGENTS.md
├── SECURITY.md
├── CONTRIBUTING.md
├── LICENSE
├── README.md
├── CHANGELOG.md
└── .env.example
```

---

# 26. Roadmap

## Phase 0 — Foundation

- Crear repository.
- Definir monorepo.
- Configurar frontend y backend.
- Configurar CI.
- Definir arquitectura.
- Definir contratos.
- Documentación inicial.
- Threat model.
- Configuración de desarrollo.

## Phase 1 — Infrastructure & Identity

- PostgreSQL.
- Supabase.
- Authentication.
- Profiles.
- Instance.
- Owner bootstrap.
- Multi-user.
- Invitations.
- Roles.
- Account activation.
- Secure sessions.
- RLS.
- Security tests.

## Phase 2 — Library Core

- Artists.
- Albums.
- Tracks.
- Track files.
- Genres.
- Metadata normalization.
- Ownership.
- Deduplication.
- Search.
- Pagination.
- Library isolation.

## Phase 3 — Ingestion

- Upload.
- Validation.
- Persistent jobs.
- Metadata extraction.
- Cover extraction.
- Hashes.
- Duplicate detection.
- Storage.
- Retry.
- Cancellation.
- Progress.
- Quotas.

## Phase 4 — Playback

- Authorization.
- Signed URLs.
- Range requests.
- Seek.
- Progressive playback.
- URL refresh.
- Global player.
- Queue.
- Shuffle.
- Repeat.
- Persistence.
- iOS testing.

## Phase 5 — Playlists & Library UX

- Home.
- Songs.
- Artists.
- Albums.
- Genres.
- Favorites.
- Playlists.
- CRUD.
- Reordering.
- Queue.
- Drag and drop.
- Responsive UI.

## Phase 6 — Search & Matching

- Full Text Search.
- pg_trgm.
- Fuzzy search.
- Filters.
- Confidence scoring.
- Version detection.
- Matching benchmarks.

## Phase 7 — Importers

- CSV.
- Spotify.
- YouTube / YouTube Music, if supported through compliant integrations.
- Provider contracts.
- Matching.
- Import reports.

## Phase 8 — PWA & Mobile

- Manifest.
- Installation.
- Icons.
- Responsive design.
- Offline app shell.
- Media Session.
- Lock screen.
- Background playback.
- Bluetooth.
- iOS testing.
- Cache isolation.
- Download manager future.

## Phase 9 — Release V1

- Self-hosting documentation.
- Configuration.
- Backup and restore.
- Security review.
- Deployment.
- Testing.
- Contribution guidelines.
- Release.
- Open source publication.

## Phase 10 — V1.5 Social

- Local friends.
- Friend requests.
- Accept/reject.
- Remove friends.
- Blocking.
- Profiles.
- Shared playlists.
- Privacy settings.

## Phase 11 — V2 Federation

- Remote identity.
- Instance discovery.
- Federation API.
- Remote friend requests.
- Authentication between instances.
- Signed requests.
- Replay protection.
- Rate limiting.
- Remote sharing.
- Abuse protection.
- Federation security tests.

---

# 27. MVP priorities

## Must have

- Owner.
- Multi-user.
- Invite-only users.
- Account activation.
- Secure passwords.
- Sessions.
- Profile selector.
- Private libraries.
- Upload.
- Metadata.
- Covers.
- Duplicate detection.
- Search.
- Playback.
- Seek.
- Queue.
- Shuffle.
- Repeat.
- Playlists.
- Favorites.
- Listening statistics and a yearly Wrapped.
- Dashboard.
- CSV import.
- Matching.
- PWA.
- Mobile support.
- Backup.
- Restore.
- Security.
- Self-hosting documentation.

## Nice to have

- Local friends.
- Shared playlists.
- Advanced dashboard customization.
- Spotify import, subject to API availability and restrictions.
- Additional metadata enrichment.
- Advanced matching.

## Out of scope for V1

- Decentralized friends.
- Federation.
- Remote instance discovery.
- Distributed identity.
- Social network.
- Recommendations.
- Native mobile apps.
- Advanced offline music downloads.
- Equalizer.
- Lyrics.
- Plugin ecosystem.
- Microservices.
- One-click Docker deployment.

---

# 28. Agent architecture

El desarrollo podrá distribuirse entre agentes especializados.

## Agent 0 — Architect

- Arquitectura.
- Contracts.
- Module boundaries.
- Technical decisions.
- Integration.
- Code review.
- Architectural consistency.

## Agent 1 — Backend Core

- FastAPI.
- Application layer.
- DI.
- API.
- Error handling.
- Authentication integration.

## Agent 2 — Database & Security

- Schema.
- Migrations.
- RLS.
- Ownership.
- Tenant isolation.
- Storage policies.
- Security tests.

## Agent 3 — Frontend & UX

- Svelte 5 + Vite.
- UI.
- Navigation.
- Library.
- Playlist.
- Dashboard.
- Admin.
- Responsive design.

## Agent 4 — Player

- Audio engine.
- Player state.
- Queue.
- Media Session.
- Seek.
- Mobile testing.

## Agent 5 — Library & Metadata

- Metadata extraction.
- Mutagen.
- Normalization.
- Deduplication.
- Validation.
- Upload processing.

## Agent 6 — Importers & Matching

- CSV.
- Spotify.
- YouTube integrations.
- Contracts.
- Matching.
- Confidence scoring.
- Reports.

## Agent 7 — QA & Security

- Unit tests.
- Integration tests.
- Contract tests.
- E2E.
- Security.
- Performance.
- Regression.

---

# 29. Agent guidelines

Todos los agentes deberán:

- Leer la documentación de arquitectura antes de trabajar.
- Inspeccionar el código y los contratos existentes.
- Reutilizar interfaces.
- Identificar límites de módulos.
- No duplicar abstracciones.
- No saltarse las capas de arquitectura.
- No introducir dependencias innecesarias.
- No modificar módulos ajenos sin autorización.
- No realizar refactors no relacionados.
- No exponer secretos.
- No debilitar la autenticación.
- No saltarse RLS.
- No confiar en validaciones del frontend.
- No confiar en IDs de ownership proporcionados por el cliente.
- No descargar audio de Spotify o YouTube.
- Mantener providers sustituibles.
- Ejecutar tests, lint y typecheck.
- Documentar cambios.

## Definition of Done

Una tarea estará terminada cuando:

- La implementación esté completa.
- Los tests estén implementados y pasen.
- Lint pase.
- Typecheck pase.
- La seguridad haya sido revisada.
- La arquitectura se mantenga.
- La documentación esté actualizada.
- Los criterios de aceptación se cumplan.

## Agent report

Cada agente deberá entregar:

- Summary.
- Files changed.
- Tests.
- Results.
- Issues.
- Decisions.
- Blockers.

---

# 30. Filosofía de desarrollo

El proyecto no debe intentar competir con Spotify en cantidad de funcionalidades desde el primer día.

La prioridad es construir una plataforma que:

1. Funcione.
2. Sea estable.
3. Sea segura.
4. Sea fácil de utilizar.
5. Ofrezca una buena experiencia de reproducción.
6. Permita que cada usuario gestione su propia música.
7. Sea fácil de instalar y administrar.
8. Tenga una arquitectura preparada para crecer.

La descentralización social es una visión de futuro, no un requisito para lanzar la primera versión.

Primero se construirá una plataforma musical que pueda utilizarse diariamente por el propietario, su familia y sus amigos.

Después, cuando la base sea sólida, Personal Music Cloud podrá evolucionar hacia una red musical federada donde cada usuario mantenga el control de su propia instancia y su propia música.

---

# Objetivo final

**Personal Music Cloud debe permitir que cualquier persona tenga su propio servicio de música, alojado por ella misma, con su biblioteca, sus playlists, sus usuarios y sus reglas, sin depender de una plataforma centralizada.**

La primera versión será una solución personal y familiar.

La segunda versión permitirá conectar esas soluciones independientes y convertirlas en una red social musical descentralizada.

**V1: Tu música, para ti y los tuyos.**

**V2: Tu música, conectada con el mundo.**
