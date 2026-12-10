<script>
  import { onDestroy } from "svelte";
  import { assetUrl, hideBrokenImage, text } from "../lib/format.js";

  export let wrapped = null;
  export let years = [];
  export let year = new Date().getFullYear();
  export let loading = false;
  export let error = "";
  export let onChangeYear;
  export let onOpenArtist;

  const MONTHS = ["E", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];
  const MONTH_NAMES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
  ];

  let shownMinutes = 0;

  function formatMinutes(seconds) {
    const minutes = Math.round((Number(seconds) || 0) / 60);
    if (minutes < 60) return `${minutes} min`;
    const hours = Math.floor(minutes / 60);
    return `${hours} h ${minutes % 60} min`;
  }

  function formatDay(value) {
    const [y, m, d] = String(value || "").slice(0, 10).split("-").map(Number);
    if (!y || !m || !d || !MONTH_NAMES[m - 1]) return String(value || "");
    return `${d} de ${MONTH_NAMES[m - 1]}`;
  }

  // Each card fades and rises into place the first time it reaches the viewport.
  // Without IntersectionObserver (or with reduced motion) it is simply visible.
  function reveal(node, delay = 0) {
    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
    if (reduced || typeof IntersectionObserver === "undefined") {
      node.classList.add("is-visible");
      return {};
    }
    node.style.setProperty("--reveal-delay", `${delay}ms`);
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          entry.target.classList.add("is-visible");
          observer.unobserve(entry.target);
        }
      },
      { threshold: 0.12 },
    );
    observer.observe(node);
    return {
      destroy() {
        observer.disconnect();
      },
    };
  }

  $: totalMinutes = Math.round((wrapped?.total_seconds || 0) / 60);
  $: hours = Math.floor(shownMinutes / 60);
  $: restMinutes = shownMinutes % 60;
  $: topArtists = wrapped?.top_artists || [];
  $: podium = topArtists.slice(0, 3);
  $: restArtists = topArtists.slice(3);
  $: maxArtistSeconds = Math.max(1, topArtists[0]?.seconds || 0);
  $: topTrack = wrapped?.top_tracks?.[0] || null;
  $: otherTracks = (wrapped?.top_tracks || []).slice(1, 7);
  $: maxTrackPlays = Math.max(1, ...(wrapped?.top_tracks || []).map((item) => item.plays || 0));
  $: albums = wrapped?.top_albums || [];
  $: maxMonth = Math.max(1, ...(wrapped?.monthly || []).map((item) => item.seconds));

  // The data arrives after the page mounts, so the count-up follows the value
  // instead of the mount: it starts once, when the real total is known.
  let animatedTarget = -1;
  let frame = 0;

  function animateTotal(target) {
    cancelAnimationFrame(frame);
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
    if (reduced || !target) {
      shownMinutes = target;
      return;
    }
    const duration = 1100;
    const start = performance.now();
    const step = (now) => {
      const progress = Math.min(1, (now - start) / duration);
      shownMinutes = Math.round(target * (1 - Math.pow(1 - progress, 3)));
      if (progress < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
  }

  $: if (totalMinutes !== animatedTarget) {
    animatedTarget = totalMinutes;
    animateTotal(totalMinutes);
  }

  onDestroy(() => cancelAnimationFrame(frame));
</script>

<section class="wrapped-page">
  <header class="wrapped-heading">
    <span>Tu año en música</span>
    <h2>Wrapped <em>{year}</em></h2>
  </header>

  {#if years.length > 1}
    <div class="wrapped-years" role="group" aria-label="Elegir año">
      {#each years as option}
        <button class:active={option === year} onclick={() => onChangeYear(option)}>{option}</button>
      {/each}
    </div>
  {/if}

  {#if loading}
    <p class="wrapped-status">Cargando tus estadísticas…</p>
  {:else if error}
    <p class="error">{error}</p>
  {:else if wrapped}
    {#if wrapped.total_plays === 0}
      <section class="wrapped-empty">
        <h3>Todavía no hay escuchas en {year}</h3>
        <p>
          Reproduce música y aquí aparecerán tus artistas, tus minutos y tu canción más
          escuchada de {year}. Las estadísticas empiezan a contarse desde ahora.
        </p>
      </section>
    {:else}
      <div class="wrapped-story">
        <section class="wrapped-card wrapped-hero" use:reveal>
          <span class="wrapped-aurora a1" aria-hidden="true"></span>
          <span class="wrapped-aurora a2" aria-hidden="true"></span>
          <span class="wrapped-aurora a3" aria-hidden="true"></span>
          <span class="wrapped-hero-year" aria-hidden="true">{year}</span>
          <p class="wrapped-kicker">Has escuchado</p>
          <strong class="wrapped-total">
            {hours > 0 ? `${hours} h ${restMinutes} min` : `${shownMinutes} min`}
          </strong>
          <p class="wrapped-sub">de música en {year}</p>
          <div class="wrapped-chips">
            <span><strong>{wrapped.total_plays}</strong> reproducciones</span>
            <span><strong>{wrapped.unique_artists}</strong> artistas</span>
            <span><strong>{wrapped.unique_tracks}</strong> canciones</span>
          </div>
        </section>

        {#if topTrack}
          <section class="wrapped-card wrapped-feature" use:reveal={60}>
            <p class="wrapped-kicker">Tu canción del año</p>
            <div class="wrapped-feature-body">
              <div class="wrapped-feature-cover">
                {#if topTrack.cover_url}
                  <img src={assetUrl(topTrack.cover_url)} alt="" loading="lazy" decoding="async" onerror={hideBrokenImage} />
                {:else}
                  ♫
                {/if}
              </div>
              <div class="wrapped-feature-copy">
                <h3>{text(topTrack.title, "Canción sin título")}</h3>
                <button class="wrapped-link" onclick={() => onOpenArtist(topTrack.artist)}>
                  {text(topTrack.artist, "Artista desconocido")}
                </button>
                <p>{topTrack.plays} reproducciones · {formatMinutes(topTrack.seconds)}</p>
              </div>
            </div>
          </section>
        {/if}

        {#if podium.length}
          <section class="wrapped-card" use:reveal={90}>
            <p class="wrapped-kicker">Tus artistas</p>
            <h3>Los que más sonaron</h3>
            <div class="wrapped-podium">
              {#each podium as artist, index}
                <article class="wrapped-podium-item" class:first={index === 0} style={`--delay: ${index * 90}ms`}>
                  <button type="button" onclick={() => onOpenArtist(artist.name)} aria-label={`Abrir ${artist.name}`}>
                    <span class="wrapped-podium-art">
                      {#if artist.cover_url}
                        <img src={assetUrl(artist.cover_url)} alt="" loading="lazy" decoding="async" onerror={hideBrokenImage} />
                      {:else}
                        {text(artist.name, "?").slice(0, 1).toUpperCase()}
                      {/if}
                    </span>
                    <span class="wrapped-podium-rank">{index + 1}</span>
                  </button>
                  <strong>{artist.name}</strong>
                  <small>{formatMinutes(artist.seconds)}</small>
                </article>
              {/each}
            </div>
            {#if restArtists.length}
              <div class="wrapped-rank-list">
                {#each restArtists as artist, index}
                  <article use:reveal={index * 30}>
                    <span class="wrapped-rank">{index + 4}</span>
                    <span class="wrapped-rank-art">
                      {#if artist.cover_url}
                        <img src={assetUrl(artist.cover_url)} alt="" loading="lazy" decoding="async" onerror={hideBrokenImage} />
                      {:else}
                        {text(artist.name, "?").slice(0, 1).toUpperCase()}
                      {/if}
                    </span>
                    <div class="wrapped-rank-copy">
                      <button class="wrapped-rank-name" onclick={() => onOpenArtist(artist.name)}>{artist.name}</button>
                      <span class="wrapped-meter">
                        <span style={`width: ${Math.max(4, Math.round((artist.seconds / maxArtistSeconds) * 100))}%`}></span>
                      </span>
                    </div>
                    <small>{formatMinutes(artist.seconds)}</small>
                  </article>
                {/each}
              </div>
            {/if}
          </section>
        {/if}

        {#if otherTracks.length}
          <section class="wrapped-card" use:reveal={110}>
            <p class="wrapped-kicker">Tus canciones</p>
            <h3>En bucle todo el año</h3>
            <div class="wrapped-tracks">
              {#each otherTracks as track, index}
                <article class="wrapped-track">
                  <span class="wrapped-track-rank">{index + 2}</span>
                  <span class="wrapped-track-cover">
                    {#if track.cover_url}
                      <img src={assetUrl(track.cover_url)} alt="" loading="lazy" decoding="async" onerror={hideBrokenImage} />
                    {:else}
                      ♫
                    {/if}
                  </span>
                  <div class="wrapped-track-copy">
                    <button class="wrapped-track-title" onclick={() => onOpenArtist(track.artist)}>
                      <strong>{text(track.title, "Canción sin título")}</strong>
                      <small>{text(track.artist, "Artista desconocido")}</small>
                    </button>
                    <span class="wrapped-meter">
                      <span
                        style={`--i: ${index}; width: ${Math.max(4, Math.round((track.plays / maxTrackPlays) * 100))}%`}
                      ></span>
                    </span>
                  </div>
                  <span class="wrapped-track-plays">{track.plays} ×</span>
                </article>
              {/each}
            </div>
          </section>
        {/if}

        {#if albums.length}
          <section class="wrapped-card" use:reveal={130}>
            <p class="wrapped-kicker">Tus álbumes</p>
            <h3>Las portadas del año</h3>
            <div class="wrapped-albums">
              {#each albums.slice(0, 6) as album, index}
                <article class="wrapped-album" style={`--delay: ${index * 60}ms`}>
                  <span class="wrapped-album-cover">
                    {#if album.cover_url}
                      <img src={assetUrl(album.cover_url)} alt="" loading="lazy" decoding="async" onerror={hideBrokenImage} />
                    {:else}
                      ♫
                    {/if}
                  </span>
                  <strong>{album.name}</strong>
                  <button class="wrapped-link" onclick={() => onOpenArtist(album.artist)}>{album.artist}</button>
                  <small>{formatMinutes(album.seconds)}</small>
                </article>
              {/each}
            </div>
          </section>
        {/if}

        <section class="wrapped-card" use:reveal={150}>
          <p class="wrapped-kicker">Cómo escuchaste {year}</p>
          <h3>Tu año, mes a mes</h3>
          <div class="wrapped-months" role="img" aria-label={`Minutos por mes de ${year}`}>
            {#each wrapped.monthly as month, index}
              <span class="wrapped-month" title={`${MONTH_NAMES[index]}: ${formatMinutes(month.seconds)}`}>
                <span class="wrapped-month-track">
                  <span
                    class="wrapped-month-bar"
                    style={`--i: ${index}; height: ${Math.max(3, Math.round((month.seconds / maxMonth) * 100))}%`}
                  ></span>
                </span>
                <small>{MONTHS[index]}</small>
              </span>
            {/each}
          </div>
          <div class="wrapped-notes">
            {#if wrapped.busiest_day}
              <p class="wrapped-note">
                <span aria-hidden="true">★</span>
                Tu día más musical fue el <b>{formatDay(wrapped.busiest_day.date)}</b> con
                <b>{formatMinutes(wrapped.busiest_day.seconds)}</b>.
              </p>
            {/if}
            {#if wrapped.first_play}
              <p class="wrapped-note">
                <span aria-hidden="true">♪</span>
                Tu primera escucha del año fue el <b>{formatDay(wrapped.first_play)}</b>.
              </p>
            {/if}
          </div>
        </section>
      </div>
    {/if}
  {:else}
    <p class="wrapped-status">Sin datos todavía.</p>
  {/if}
</section>
