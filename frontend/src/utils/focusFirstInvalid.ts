// react-hook-form can't focus our inputs itself (shadcn components don't forward refs on React 18),
// so after a failed submit we focus the first control marked aria-invalid.
export function focusFirstInvalid(container: HTMLElement | null) {
  requestAnimationFrame(() => {
    container?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  });
}
