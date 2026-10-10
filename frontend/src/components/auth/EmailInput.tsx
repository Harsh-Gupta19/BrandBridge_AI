import { Mail } from "lucide-react";
import type { ComponentProps } from "react";

import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";

import styles from "./AuthInput.module.scss";

export const EmailInput = (props: Omit<ComponentProps<"input">, "type">) => {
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
      />
    </InputGroup>
  );
};
