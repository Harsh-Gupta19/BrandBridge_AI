import { useEffect, useRef, useState } from "react";

/**
 * Saves `value` a moment after it stops changing. `save` returns false (or throws) when it
 * didn't save. Skips the first value, which is what was loaded.
 */
export function useAutosave<T>(
  value: T,
  save: (value: T) => Promise<boolean>,
  { enabled = true, delayMs = 1200 }: { enabled?: boolean; delayMs?: number } = {},
) {
  const [savedAt, setSavedAt] = useState<Date | null>(null);
  const [saving, setSaving] = useState(false);
  const saveRef = useRef(save);
  saveRef.current = save;
  const serialized = JSON.stringify(value);
  const lastRef = useRef(serialized);

  useEffect(() => {
    if (!enabled || serialized === lastRef.current) return;
    const timer = window.setTimeout(async () => {
      setSaving(true);
      try {
        if (await saveRef.current(JSON.parse(serialized) as T)) {
          lastRef.current = serialized;
          setSavedAt(new Date());
        }
      } catch {
        // The next change tries again; "Save and continue" shows the error if it persists.
      } finally {
        setSaving(false);
      }
    }, delayMs);
    return () => window.clearTimeout(timer);
  }, [serialized, enabled, delayMs]);

  return { savedAt, saving };
}
