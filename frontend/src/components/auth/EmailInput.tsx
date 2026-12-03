import { Mail } from "lucide-react";
import type { ComponentProps } from "react";

import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";
import { cleanEmail } from "@/utils/cleanEmail";

import styles from "./AuthInput.module.scss";

export const EmailInput = ({ onChange, ...props }: Omit<ComponentProps<"input">, "type">) => {
  return (
    <InputGroup className={styles.field}>
      <InputGroupAddon className={styles.leadingIcon}>
        <Mail aria-hidden />
      </InputGroupAddon>
      <InputGroupInput
        type="email"
        inputMode="email"
        autoCapitalize="none"
        spellCheck={false}
        className={styles.input}
        {...props}
        onChange={(event) => {
          const cleaned = cleanEmail(event.target.value);
          if (cleaned !== event.target.value) event.target.value = cleaned;
          onChange?.(event);
        }}
      />
    </InputGroup>
  );
};
