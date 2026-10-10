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
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./ChipInput.module.scss";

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
    <div className={mergeClassProp(common.stackSmall, className)}>
      {values.length ? (
        <ul className={styles.chips}>
          {values.map((value) => (
            <li key={value}>
              <Badge variant="outline" className={common.chip}>
                {renderLabel(value)}
                <button
                  type="button"
                  onClick={() => onChange(values.filter((entry) => entry !== value))}
                  aria-label={trans("creatorSetup.chips.remove", { item: renderLabel(value) })}
                  className={common.chipRemove}
                >
                  <X className={common.chipRemoveIcon} aria-hidden />
                </button>
              </Badge>
            </li>
          ))}
        </ul>
      ) : null}
      {!atLimit ? (
        <InputGroup className={styles.addField}>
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
