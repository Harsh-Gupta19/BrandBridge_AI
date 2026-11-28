import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

import styles from "./Choice.module.scss";

interface ChoiceProps<T extends string> {
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  label: string;
}

// A single choice among a few options (platform, stage, creator scope).
export function Choice<T extends string>({ value, options, onChange, label }: ChoiceProps<T>) {
  return (
    <ToggleGroup
      type="single"
      variant="outline"
      size="sm"
      value={value}
      aria-label={label}
      className={styles.choice}
      onValueChange={(next) => next && onChange(next as T)}
    >
      {options.map((o) => (
        <ToggleGroupItem key={o.value} value={o.value} className={styles.option}>
          {o.label}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}
