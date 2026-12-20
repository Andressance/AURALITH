<script>
  import { formatTime, text } from "../lib/format.js";

  export let resume;
  export let onResume;
  export let onDismiss;
</script>

<section class="continue-listening" aria-label="Seguir escuchando">
  <div class="continue-text">
    <small>Seguir escuchando</small>
    <strong>{text(resume.currentTrack.title, "Canción sin título")}</strong>
    <span>
      {text(resume.currentTrack.artist, "Artista desconocido")} · {formatTime(resume.position)} · {resume.queue.length} en la cola
    </span>
  </div>
  <div class="continue-actions">
    <button class="continue-resume" onclick={onResume} aria-label={`Reanudar ${text(resume.currentTrack.title, "la última canción")}`}>
      Reanudar
    </button>
    <button class="continue-dismiss" onclick={onDismiss} aria-label="Descartar lo último que escuchaste" title="Descartar">×</button>
  </div>
</section>
