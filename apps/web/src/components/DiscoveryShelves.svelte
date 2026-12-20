<script>
  import SongList from "./SongList.svelte";

  export let recent = [];
  export let forYou = [];
  export let currentTrack;
  export let isPlaying;
  export let onPlayTrack;
  export let onEnqueue;
  export let onShare = () => {};
</script>

{#if recent.length || forYou.length}
  <div class="discovery-shelves">
    {#if recent.length}
      <section class="discovery-shelf" aria-label="Escuchado hace poco">
        <h3>Escuchado hace poco</h3>
        <div class="discovery-list">
          <SongList
            tracks={recent}
            {currentTrack}
            {isPlaying}
            {onPlayTrack}
            {onEnqueue}
            {onShare}
          />
        </div>
      </section>
    {/if}
    {#if forYou.length}
      <section class="discovery-shelf" aria-label="Para ti">
        <h3>Para ti</h3>
        <SongList
          tracks={forYou}
          {currentTrack}
          {isPlaying}
          {onPlayTrack}
          {onEnqueue}
          {onShare}
        />
      </section>
    {/if}
  </div>
{/if}
