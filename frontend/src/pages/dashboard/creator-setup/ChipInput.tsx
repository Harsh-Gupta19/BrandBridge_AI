import { Plus, X } from "lucide-react";
import { type KeyboardEvent, useState } from "react";

import { FormError } from "@/components/FormError";
import { Badge } from "@/components/ui/badge";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";

type ChipInputProps = {
  id: string;
  values: string[];
  onChange: (values: string[]) => void;
  placeholder: string;
  /** Accessible name for the text box. */
  label: string;
  renderLabel?: (value: string) => string;
  max?: number;
  maxLength?: number;
  invalid?: boolean;
  describedBy?: string;
  className?: string;
};

// Free-text list: removable chips plus a box to add your own (topics, own formats, exclusions).
export function ChipInput({
  id,
  values,
  onChange,
  placeholder,
  label,
  renderLabel = (value) => value,
  max,
  maxLength = 40,
  invalid,
  describedBy,
  className,
}: ChipInputProps) {
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string>();
  const atLimit = max !== undefined && values.length >= max;

  const add = () => {
    const value = draft.trim().replace(/\s+/g, " ");
    if (!value) return;
    if (value.length > maxLength) {
      setError(trans("creatorSetup.chips.tooLong", { max: maxLength }));
      return;
    }
    if (values.some((existing) => existing.toLowerCase() === value.toLowerCase())) {
      setError(trans("creatorSetup.chips.duplicate"));
      return;
    }
    if (atLimit) {
      setError(trans("creatorSetup.chips.limit", { max: max ?? 0 }));
      return;
    }
    onChange([...values, value]);
    setDraft("");
    setError(undefined);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") {
      // Enter adds the chip instead of submitting the step.
      event.preventDefault();
      add();
    }
  };

  const errorId = `${id}-chip-error`;

  return (
    <div className={cn("grid gap-2", className)}>
      {values.length ? (
        <ul className="flex flex-wrap gap-2">
          {values.map((value) => (
            <li key={value}>
              <Badge variant="outline" className="h-7 gap-1.5 pr-1 pl-2.5 text-sm font-normal">
                {renderLabel(value)}
                <button
                  type="button"
                  onClick={() => onChange(values.filter((entry) => entry !== value))}
                  aria-label={trans("creatorSetup.chips.remove", { item: renderLabel(value) })}
                  className="flex size-5 items-center justify-center rounded-full text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
                >
                  <X className="size-3" aria-hidden />
                </button>
              </Badge>
            </li>
          ))}
        </ul>
      ) : null}
      {!atLimit ? (
        <InputGroup className="max-w-md">
          <InputGroupInput
            id={id}
            value={draft}
            onChange={(event) => {
              setDraft(event.target.value);
              setError(undefined);
            }}
            onKeyDown={onKeyDown}
            placeholder={placeholder}
            aria-label={label}
            aria-invalid={invalid || Boolean(error) || undefined}
            aria-describedby={
              [error ? errorId : null, describedBy].filter(Boolean).join(" ") || undefined
            }
          />
          <InputGroupAddon align="inline-end">
            <InputGroupButton onClick={add} disabled={!draft.trim()}>
              <Plus aria-hidden />
              {trans("creatorSetup.chips.add")}
            </InputGroupButton>
          </InputGroupAddon>
        </InputGroup>
      ) : null}
      <FormError id={errorId} message={error} />
    </div>
  );
}
