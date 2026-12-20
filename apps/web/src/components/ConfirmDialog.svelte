<script>
  // Native window.confirm is easy to miss and hard to tap on phones. This dialog
  // keeps focus inside, closes on Escape and restores focus to the trigger.
  import { onMount, tick } from "svelte";

  export let title = "¿Seguro?";
  export let message = "";
  export let confirmLabel = "Aceptar";
  export let cancelLabel = "Cancelar";
  export let danger = true;
  export let onResolve;

  let dialog;
  let cancelButton;
  let previousFocus = null;

  onMount(async () => {
    previousFocus = document.activeElement;
    await tick();
    cancelButton?.focus();
  });

  function close(result) {
    if (previousFocus && typeof previousFocus.focus === "function") {
      previousFocus.focus();
    }
    onResolve(result);
  }

  function handleKeydown(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      close(false);
      return;
    }
    if (event.key !== "Tab" || !dialog) return;
    const focusable = [...dialog.querySelectorAll("button:not(:disabled)")];
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
</script>

<svelte:window onkeydown={handleKeydown} />

<div
  class="confirm-backdrop"
  role="presentation"
  onclick={(event) => { if (event.target === event.currentTarget) close(false); }}
>
  <div
    class="confirm-dialog"
    role="alertdialog"
    aria-modal="true"
    aria-labelledby="confirm-title"
    aria-describedby="confirm-message"
    bind:this={dialog}
  >
    <h2 id="confirm-title">{title}</h2>
    <p id="confirm-message">{message}</p>
    <div class="confirm-actions">
      <button type="button" class="confirm-cancel" bind:this={cancelButton} onclick={() => close(false)}>
        {cancelLabel}
      </button>
      <button
        type="button"
        class="confirm-accept"
        class:confirm-danger={danger}
        class:confirm-primary={!danger}
        onclick={() => close(true)}
      >
        {confirmLabel}
      </button>
    </div>
  </div>
</div>
