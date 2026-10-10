// react-hook-form can't focus our inputs itself (shadcn components don't forward refs on React 18),
// so after a failed submit we focus the first control marked aria-invalid.
export function focusFirstInvalid(container: HTMLElement | null) {
  requestAnimationFrame(() => {
    const first = container?.querySelector<HTMLElement>('[aria-invalid="true"]');
    if (!first) return;
    // Bring it into view first: on long pages the field can be far above the submit button.
    first.scrollIntoView?.({ behavior: "smooth", block: "center" });
    first.focus({ preventScroll: true });
  });
}
